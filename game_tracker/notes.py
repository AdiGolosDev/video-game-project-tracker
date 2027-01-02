"""Tasks, ideas, questions, decisions, milestones and their phases. One table, because one often turns into another.

Nothing is deleted: what he doesn't want is dropped. Every change is logged with the state before it, for undo
and for the timeline. `who` is "user", "import" or later the name of an agent.
"""

import json
import re
import secrets
import time

from game_tracker.review import Refused

# The first state is the one a new entry gets
STATES = {
    "task": ("todo", "doing", "waiting", "done", "dropped"),  # waiting: for the user. `need` says what he should do
    "idea": ("open", "proposed", "dropped"),  # proposed: by an agent, needs his yes
    "question": ("open", "answered", "dropped"),
    "decision": ("stands", "replaced"),
    "milestone": ("planned", "next", "now", "waiting", "done", "dropped"),
    "phase": ("planned", "doing", "built", "waiting", "done", "dropped"),  # built: finished, but nothing for him to test
}
FINISHED = ("done", "dropped", "answered", "replaced")
PRIORITIES = ("now", "next", "later")
USER = "user"
LONGEST_TITLE = 200
LONGEST_NEED = 1000
LONGEST_TEXT = 20_000
LONGEST_PHOTO = 4_000_000
PHOTO_NAME = re.compile(r"[0-9a-f]{32}\.jpg")

TABLES = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE, -- Made where it was written, so sending it twice doesn't make two
    kind TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', area TEXT, state TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'next', need TEXT, answer TEXT, position REAL,
    milestone INTEGER REFERENCES notes, topic INTEGER, -- The review topic it is about
    photos TEXT NOT NULL DEFAULT '[]',
    made_by TEXT NOT NULL, idea_of TEXT, source TEXT,
    created REAL NOT NULL, changed REAL NOT NULL, finished REAL, finished_by TEXT
);
CREATE TABLE IF NOT EXISTS note_log (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, who TEXT NOT NULL, note INTEGER NOT NULL,
    before TEXT, after TEXT NOT NULL, undone INTEGER NOT NULL DEFAULT 0
);
"""
# What can be given when writing or changing an entry
FIELDS = ("kind", "title", "text", "area", "state", "priority", "need", "answer", "milestone", "topic", "photos")


def clean_photo(data):
    """Returns the JPEG without everything that isn't the picture, such as the place where it was taken."""
    if len(data) > LONGEST_PHOTO:
        raise Refused("This photo is too big.")
    if data[:2] != b"\xff\xd8":
        raise Refused("Only JPEG photos work.")
    clean, at = bytearray(data[:2]), 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        kind, size = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
        if kind == 0xDA:  # From here on it is only the picture
            end = data.rfind(b"\xff\xd9")
            if end < at:
                break
            return bytes(clean + data[at:end + 2])
        if size < 2:
            break
        if not (0xE1 <= kind <= 0xEF or kind == 0xFE):  # Notes of cameras and programs
            clean += data[at:at + 2 + size]
        at += 2 + size
    raise Refused("This photo is damaged.")


class Notes:
    def __init__(self, store):
        self.store = store
        self.photos = store.data / "photos"
        self.photos.mkdir(mode=0o700, exist_ok=True)

    def all(self):
        with self.store.open() as db:
            return [self.visible(row) for row in db.execute("SELECT * FROM notes ORDER BY position IS NULL, position, id DESC")]

    @staticmethod
    def visible(row):
        return {**{key: row[key] for key in row.keys() if key != "key"}, "photos": json.loads(row["photos"])}

    def add(self, key, text, who=USER, **values):
        """Saves a new entry. The first line becomes its title. Returns its id."""
        if not isinstance(key, str) or not 8 <= len(key) <= 100:
            raise Refused("This note has no valid key.")
        values = {"kind": "idea", **values}
        if "title" not in values:
            whole = text.strip() if isinstance(text, str) else ""
            values["title"], _, rest = whole.partition("\n")
            if len(values["title"]) > LONGEST_TITLE:  # One long paragraph: a short title, and all of it below
                values["title"], rest = values["title"][:80].rpartition(" ")[0] + "…", whole
            text = rest if isinstance(text, str) else text
        values["text"] = text
        with self.store.change(revision=False) as db:
            return self.add_in(db, key, values, who)

    def add_in(self, db, key, values, who):
        """The same as part of a bigger change. Everything that is given stands in values."""
        known = db.execute("SELECT id FROM notes WHERE key = ?", (key,)).fetchone()
        if known:
            return known["id"]  # It arrived before, only the answer got lost
        now, values = time.time(), {"text": "", **values}
        note = {"key": key, "made_by": who, "idea_of": values.pop("idea_of", None), "source": values.pop("source", None),
                "position": values.pop("position", None), "created": now, "priority": "next"}
        return self.save(db, None, note | self.checked(db, values, note), who, now)[0]

    def change(self, number, changes, who=USER):
        """Returns the id of the log line, for undo."""
        if not isinstance(changes, dict) or set(changes) - set(FIELDS):
            raise Refused("This can't be changed.")
        with self.store.change(revision=False) as db:
            return self.change_in(db, number, changes, who)

    def change_in(self, db, number, changes, who, words=None):
        row = db.execute("SELECT * FROM notes WHERE id = ?", (number,)).fetchone()
        if row is None:
            raise Refused("This entry is gone. Reload the page.")
        before = dict(row)
        return self.save(db, before, before | self.checked(db, changes, before), who, time.time(), words)[1]

    def checked(self, db, values, before):
        """Returns the values as they are saved, or refuses."""
        values = dict(values)
        kind = values.get("kind", before.get("kind"))
        if kind not in STATES:
            raise Refused("Unknown kind of entry.")
        if "kind" in values and kind != before.get("kind"):
            values.setdefault("state", STATES[kind][0])
        if "state" in values and values["state"] not in STATES[kind]:
            raise Refused(f"This can't be {values['state']}.")
        if values.get("priority", "next") not in PRIORITIES:
            raise Refused("Unknown priority.")
        for field, longest in (("title", LONGEST_TITLE), ("text", LONGEST_TEXT), ("need", LONGEST_NEED), ("answer", LONGEST_TEXT), ("area", 50)):
            if field in values:
                value = "" if values[field] is None else values[field]
                if not isinstance(value, str) or len(value) > longest:
                    raise Refused("This text is too long.")
                values[field] = value.strip() or (None if field in ("need", "answer", "area") else "")
        # An answer counts wherever he types it. The old one sent again, after the question was opened again, is no new answer.
        new_answer = values.get("answer") and values["answer"] != before.get("answer")
        if new_answer and kind == "question" and values.get("state", before.get("state")) == "open":
            values["state"] = "answered"
        if "title" in values and not values["title"]:
            raise Refused("Write something first.")
        if values.get("milestone") is not None and not db.execute(
                "SELECT 1 FROM notes WHERE id = ? AND kind = 'milestone'", (values["milestone"],)).fetchone():
            raise Refused("This milestone is gone. Reload the page.")
        if kind == "phase" and values.get("milestone", before.get("milestone")) is None:
            raise Refused("A phase belongs to a milestone.")
        if values.get("topic") is not None and not db.execute("SELECT 1 FROM topics WHERE id = ?", (values["topic"],)).fetchone():
            raise Refused("This topic is gone. Reload the page.")
        if "photos" in values:
            names = values["photos"]
            if not isinstance(names, list) or not all(isinstance(name, str) and PHOTO_NAME.fullmatch(name) and (self.photos / name).exists() for name in names):
                raise Refused("A photo is missing. Add it again.")
            values["photos"] = json.dumps(names)
        return values

    def save(self, db, before, after, who, now, words=None):
        """words: what he wrote, if an agent closes a task or phase for him (see closing.py)."""
        # The last word is his, whichever command asks for it
        closes = bool(words) and after["kind"] in ("task", "phase") and after["state"] == "done"
        if who.startswith("agent") and not closes and (after["kind"] == "milestone" or after["kind"] == "phase" and after["state"] in ("done", "dropped")):
            raise Refused("Only the user decides this, on the tracker's page.")
        if who.startswith("agent") and not closes and before and before["state"] == "waiting" and after["state"] != "waiting":
            raise Refused(f"#{before['id']} waits for the user. Only he takes it off his list, with Done or Send back.")
        after = {**after, "changed": now}
        if before is None or after["state"] != before["state"]:
            finished = after["state"] in FINISHED
            after |= {"finished": now if finished else None, "finished_by": who if finished else None}
        after.setdefault("id", None)
        names = list(after)
        number = db.execute(f"INSERT OR REPLACE INTO notes ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", list(after.values())).lastrowid
        after["id"] = number
        line = db.execute("INSERT INTO note_log (at, who, note, before, after) VALUES (?, ?, ?, ?, ?)",
                          (now, who, number, json.dumps(before) if before else None, json.dumps(after))).lastrowid
        if before and who != "import" and before["kind"] in ("task", "phase"):
            if after["state"] == "done" and before["state"] != "done":
                self.store.closing.clean(db, before, line, who, words)
            elif before["state"] == "done" and after["state"] != "done":
                self.store.closing.restore(db, number)
        return number, line

    def undo(self, number):
        with self.store.change(revision=False) as db:
            line = db.execute("SELECT * FROM note_log WHERE id = ? AND NOT undone", (number,)).fetchone()
            if line is None or not line["before"]:
                raise Refused("This can't be undone any more.")
            if db.execute("SELECT 1 FROM note_log WHERE note = ? AND id > ? AND NOT undone", (line["note"], number)).fetchone():
                raise Refused("It was changed again since, so this can't be undone.")
            before = json.loads(line["before"])
            db.execute(f"INSERT OR REPLACE INTO notes ({', '.join(before)}) VALUES ({', '.join('?' * len(before))})", list(before.values()))
            db.execute("UPDATE note_log SET undone = 1 WHERE id = ?", (number,))
            if json.loads(line["after"])["state"] == "done" and before["state"] != "done":
                self.store.closing.restore(db, line["note"])

    def log(self, number):
        """What happened to one entry, newest first."""
        with self.store.open() as db:
            lines = []
            for row in db.execute("SELECT * FROM note_log WHERE note = ? AND NOT undone ORDER BY id DESC", (number,)):
                before, after = json.loads(row["before"] or "{}"), json.loads(row["after"])
                changed = {key: after[key] for key in ("kind", "title", "text", "area", "state", "priority", "need", "answer")
                           if after.get(key) != before.get(key) and (before or after.get(key))}
                lines.append({"at": row["at"], "who": row["who"], "new": not before, "changed": changed})
            return lines

    def add_photo(self, data):
        name = secrets.token_hex(16) + ".jpg"
        temporary = self.photos / "new.tmp"
        with self.store.lock:
            temporary.write_bytes(clean_photo(data))
            temporary.replace(self.photos / name)
        return name

    def edit_all(self, plan, trial):
        """plan: [{"note": 12, "area": "SFX", "title": "..."}, {"from_area": "Old name", "area": "Music"}]. In the history it is an import, not him."""
        lines = []
        with self.store.change(keep=not trial, revision=False) as db:
            for entry in plan:
                changes = {key: entry[key] for key in ("area", "title") if key in entry}
                if "note" in entry:
                    numbers = [entry["note"]]
                else:
                    numbers = [row["id"] for row in db.execute("SELECT id FROM notes WHERE area = ? ORDER BY id", (entry["from_area"],))]
                for number in numbers:
                    row = db.execute("SELECT * FROM notes WHERE id = ?", (number,)).fetchone()
                    if row is None:
                        raise Refused(f"There is no entry {number}. Nothing was changed.")
                    new = {key: value for key, value in changes.items() if row[key] != value}
                    if new:
                        self.change_in(db, number, new, "import")
                        lines.append(f"#{number} {row['title']}: " + ", ".join(f"{key} {row[key]!r} -> {value!r}" for key, value in new.items()))
        return [*(lines or ["Nothing to change."]), "This was only a trial. Nothing was changed." if trial else "Saved."]

    def import_all(self, entries, trial):
        """Fills in entries from a list: [{key, kind, title, ...}]. A milestone is given by its key, a topic as "area/name".
        Entries that are already there stay as they are. Only with "update" they get a new text, or a task becomes a phase.
        Returns what it does as lines of text."""
        lines = []

        def milestone(key):
            row = db.execute("SELECT id FROM notes WHERE key = ? AND kind = 'milestone'", ("import/" + key,)).fetchone()
            if row is None:
                raise Refused(f"There is no milestone {key}. Nothing was changed.")
            return row["id"]

        with self.store.change(keep=not trial, revision=False) as db:
            now = time.time()
            for position, entry in enumerate(entries, 1):
                entry = dict(entry)
                key = "import/" + entry.pop("key")
                known = db.execute("SELECT * FROM notes WHERE key = ?", (key,)).fetchone()
                update = entry.pop("update", False)
                if known and not update:
                    continue
                if update and not known:
                    raise Refused(f"There is no entry {key} to update. Nothing was changed.")
                if entry.get("milestone"):
                    entry["milestone"] = milestone(entry["milestone"])
                if update:
                    lines += self.update_imported(db, dict(known), entry, position, now)
                    continue
                if entry.get("topic"):
                    area, _, name = entry["topic"].partition("/")
                    found = db.execute("SELECT id FROM topics WHERE area = ? AND name = ?", (area, name)).fetchall()
                    if len(found) != 1:
                        raise Refused(f"There is no single topic {entry['topic']}. Nothing was changed.")
                    entry["topic"] = found[0]["id"]
                note = {"key": key, "made_by": "import", "idea_of": entry.pop("idea_of", None), "source": entry.pop("source", None),
                        "position": position, "created": now, "priority": "next", "text": ""}
                note |= self.checked(db, entry, note)
                self.save(db, None, note, "import", now)
                lines.append(f"{note['kind']}, {note['state']}: {note['title']}")
        return lines

    def update_imported(self, db, known, entry, position, now):
        """Another text, or a task that becomes a phase: number, history and what waits for him stay."""
        if set(entry) - {"text", "kind", "milestone"} or entry.get("kind", "phase") != "phase" or "kind" in entry and known["kind"] not in ("task", "phase"):
            raise Refused(f"#{known['id']}: an update changes the text, or turns a task into a phase. Nothing was changed.")
        new, what = {}, []
        if "text" in entry and entry["text"].strip() != known["text"]:
            wrote = [row["who"] for row in db.execute("SELECT who, before, after FROM note_log WHERE note = ? AND NOT undone ORDER BY id", (known["id"],))
                     if json.loads(row["before"] or "{}").get("text") != json.loads(row["after"])["text"]]
            if wrote[-1:] == [USER]:
                raise Refused(f"#{known['id']}: he wrote this text himself. Nothing was changed.")
            new["text"] = entry["text"]
            what.append("new text")
        if "kind" in entry and known["kind"] == "task":
            new |= {"kind": "phase", "state": {"todo": "planned"}.get(known["state"], known["state"]), "milestone": entry.get("milestone", known["milestone"])}
            what.append(f"task becomes a phase, {new['state']}")
        if not new:
            return []
        place = {"position": position} if "kind" in new else {}
        self.save(db, known, known | self.checked(db, new, known) | place, "import", now)
        return [f"#{known['id']} {known['title']}: {' and '.join(what)}"]
