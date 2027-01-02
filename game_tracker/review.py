"""Topics, rounds and what the user said about them.

A topic is the thing ("Dragon"), a round is one attempt with all its files. He judges rounds; single files can
get their own verdict. Everything he says is an entry, and entries are never deleted.
The table `feedback` always holds the newest state per file name. The sync only needs that one.
"""

import json
import re
import time
from collections import Counter
from urllib.parse import quote, urlencode

from game_tracker import history
from game_tracker import library
from game_tracker.library import DRAFT, IN_GAME, IN_USE, POTENTIAL, RATINGS

UNDO_SECONDS = 600
TOGETHER_SECONDS = 3600  # Agents often export one round over half an hour
KEPT_EARLIER = 5
LONGEST_TEXT = 20_000

TABLES = """
CREATE TABLE IF NOT EXISTS topics (id INTEGER PRIMARY KEY, area TEXT NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rounds (
    id INTEGER PRIMARY KEY, topic INTEGER NOT NULL REFERENCES topics, number INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'open', -- open, replaced or aside. Says nothing about his verdict
    replaced_by INTEGER, main TEXT, alone INTEGER NOT NULL DEFAULT 0 -- alone: he said it belongs to nothing else
);
CREATE TABLE IF NOT EXISTS pieces (
    area TEXT NOT NULL, name TEXT NOT NULL, round INTEGER NOT NULL REFERENCES rounds,
    arrived REAL, files TEXT NOT NULL DEFAULT '{}', -- The files at the last sync, to notice a rework
    PRIMARY KEY (area, name)
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY, at REAL, area TEXT NOT NULL, covers TEXT NOT NULL, -- The names it is about
    own INTEGER NOT NULL DEFAULT 0, -- A verdict only for this file, so a verdict for the round leaves it alone
    rating TEXT, comment TEXT, version TEXT,
    seen TEXT, -- {name: {"folder": ..., "files": {file: signature}}}
    snapshot TEXT, -- The commit in the history that holds exactly these files
    undo TEXT, undone INTEGER NOT NULL DEFAULT 0
);
-- What an agent said about a round: what changed, and what he should look at
CREATE TABLE IF NOT EXISTS round_notes (
    id INTEGER PRIMARY KEY, round INTEGER NOT NULL, at REAL NOT NULL, who TEXT NOT NULL, changed TEXT NOT NULL, look TEXT NOT NULL
);
-- Files that an agent has named before they arrived
CREATE TABLE IF NOT EXISTS namings (area TEXT NOT NULL, name TEXT NOT NULL, round INTEGER NOT NULL, PRIMARY KEY (area, name));
CREATE TABLE IF NOT EXISTS drafts (round INTEGER NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL, PRIMARY KEY (round, name));
"""


class Refused(Exception):
    """A request that can't be done. The text is shown to the user."""


def split_name(name):
    """Only _v<number> is the number of a round: d20_roll and dragon_head6 are just names.
    enemies/dragon_v7_idle -> (enemies/dragon, 7), items/d20_roll -> (items/d20_roll, None)"""
    folder, slash, base = name.rpartition("/")
    found = re.match(r"(.+?)_v(\d+)(?=_|$)", base)
    return (folder + slash + found[1], int(found[2])) if found else (name, None)


def title(name):
    words = name.rpartition("/")[2].replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def short(entry):
    return {key: entry[key] for key in ("at", "rating", "comment", "version")} if entry else None


def is_used(folder):
    return folder in (IN_USE, IN_GAME)


class Review:
    def __init__(self, store):
        self.store = store
        self.built_for = None
        self.topics = {}
        self.rounds = {}

    # ---------- What the page shows ----------

    def lists(self):
        """Returns {area: [topics]}. Files only change through a sync, so they are only read after a change."""
        with self.store.lock, self.store.open() as db:
            revision = self.store.get_meta(db, "revision")
            if self.built_for is None or revision != self.built_for:
                self.build(db)
                self.built_for = revision or ""
            return self.topics

    def drafts(self):
        """Returns {round: {name or "": text}}. Asked every time, so typing doesn't make everything load again."""
        drafts = {}
        with self.store.open() as db:
            for row in db.execute("SELECT * FROM drafts"):
                drafts.setdefault(row["round"], {})[row["name"]] = row["text"]
        return drafts

    def build(self, db):
        self.rounds = {}
        self.topics = {area: [] for area in library.FIND}
        said = self.said(db)
        moves = {row["name"]: row for row in db.execute("SELECT * FROM moves")}
        items = {}  # round -> [items]
        for area, find in library.FIND.items():
            rows = {row["name"]: row for row in db.execute("SELECT * FROM feedback WHERE area = ?", (area,))}
            places = {row["name"]: row["round"] for row in db.execute("SELECT name, round FROM pieces WHERE area = ?", (area,))}
            found = find(self.store.files)
            for (folder, name), files in found.items():
                if name not in places:
                    continue  # Still arriving. The end of the sync gives it a round.
                try:
                    current = library.signatures(files)
                    changed = max(path.stat().st_mtime for path in files)
                except FileNotFoundError:
                    continue  # Just being replaced by a sync, which lists everything again at its end.
                row = rows.get(name)
                item = self.describe(area, folder, name, files, current, changed, found, row, moves.get(name))
                entry = next((entry for entry in said.get((area, name), ()) if entry["rating"]), None)
                item["own"] = bool(entry and entry["own"] and item["rating"])
                if item["own"]:
                    item["last"] = short(said[area, name][0])
                items.setdefault(places[name], []).append(item)
        topics = {}
        for row in db.execute("SELECT rounds.*, topics.area, topics.name AS topic_name FROM rounds JOIN topics ON topics.id = rounds.topic "
                              "ORDER BY rounds.number DESC, rounds.id DESC"):
            if row["id"] not in items:
                continue  # All its files are gone. The history still has it.
            topic = topics.setdefault(row["topic"], {"id": row["topic"], "area": row["area"], "name": row["topic_name"], "rounds": []})
            part = self.describe_round(row, items[row["id"]], said)
            words = db.execute("SELECT * FROM round_notes WHERE round = ? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
            # Once he has judged it, what the agent said before is only history
            if words and (part["last"] is None or (part["last"]["at"] or 0) < words["at"]):
                part["agent"] = {key: words[key] for key in ("at", "who", "changed", "look")}
            topic["rounds"].append(part)
        self.add_hints(db, topics)
        for topic in topics.values():
            topic["changed"] = max(part["changed"] for part in topic["rounds"])
            self.topics[topic["area"]].append(topic)
        for area in self.topics.values():
            area.sort(key=lambda topic: topic["changed"], reverse=True)

    def describe(self, area, folder, name, files, current, changed, found, row, move):
        item = {"folder": folder, "name": name, "files": [path.name for path in files], "changed": changed,
                "rating": None, "changed_since_rating": False}
        if area == "art" and move and folder not in (IN_USE, move["target"]) and library.is_seen(current, json.loads(move["seen"])):
            # Shown in its new place right away, though its files move at the next sync
            item["moving"] = move["problem"] or "Its files move at the next sync."
            if (move["target"], name) not in found:
                item["folder"] = move["target"]
        # The game's files are often newer than a rating of the same name, and they can't be rated
        if row and row["rating"] and not is_used(folder) and self.is_rated_copy(area, item["folder"], name, row["rating"], found):
            item["rating"] = row["rating"]
            # Ratings from the old viewer only knew the time
            item["changed_since_rating"] = (changed > row["rated_at"] if row["seen"] is None
                                            else not library.is_seen(current, json.loads(row["seen"])))
        item["needs"] = self.needs_verdict(area, item, row)
        self.add_addresses(area, item, files, current, row)
        item["_"] = {"folder": folder, "paths": files, "files": current}
        return item

    @staticmethod
    def is_rated_copy(area, folder, name, rating, found):
        """A rating belongs to a name. If two folders have that name, only one of them is meant."""
        folders = [place for place in library.SHOWN[area] if (place, name) in found]
        if area != "art" or len(folders) == 1:
            return True
        return folder == (POTENTIAL if rating == "approved" else DRAFT)

    @staticmethod
    def needs_verdict(area, item, row):
        if is_used(item["folder"]):
            return False
        if item["folder"] == POTENTIAL:
            # Approved art was copied around before the tracker knew exact versions, so old ratings don't count here
            return item["changed_since_rating"] and row["seen"] is not None
        return item["rating"] is None or item["changed_since_rating"] or (area == "art" and item["rating"] == "approved")

    def describe_round(self, row, items, said):
        items.sort(key=lambda item: (is_used(item["folder"]), item["name"]))
        ratable = [item for item in items if not is_used(item["folder"])]
        targets = self.targets(items)
        entries = {entry["id"]: entry for item in items for entry in said.get((row["area"], item["name"]), ())}
        # What he said about one file must not look like his word about the whole round
        last = max(entries.values(), key=lambda entry: (not entry["own"], entry["id"]), default=None)
        verdicts = Counter(item["rating"] for item in ratable if item["rating"] and not item["own"]) \
            or Counter(item["rating"] for item in ratable if item["rating"])
        rating = verdicts.most_common(1)[0][0] if verdicts else None
        if row["state"] != "open":
            status = row["state"]
        elif any(item["needs"] for item in items):
            status = "review"
        else:
            status = rating or ("approved" if ratable else "used")
        names = [item["name"] for item in items]
        part = {
            "id": row["id"], "number": row["number"], "state": row["state"], "replaced_by": row["replaced_by"],
            "status": status, "rating": rating, "main": row["main"] if row["main"] in names else min(names, key=lambda name: (len(name), name)),
            "pieces": items, "changed": max(item["changed"] for item in items),
            "applies_to": [item["name"] for item in targets],
            "own": sum(item["own"] for item in ratable if item not in targets),
            "token": library.short_hash([[item["folder"], item["name"], item["token"]] for item in items]),
            "last": short(last),
            "alone": row["alone"],
        }
        self.rounds[row["id"]] = {**part, "area": row["area"], "topic": row["topic"]}
        return part

    @staticmethod
    def targets(items):
        """The files a verdict for the whole round is about: first those that need one,
        else all except those he judged on their own."""
        ratable = [item for item in items if not is_used(item["folder"])]
        chosen = [item for item in ratable if item["needs"]] or [item for item in ratable if not item["own"]] or ratable
        drafts = {item["name"] for item in chosen if item["folder"] == DRAFT}
        return [item for item in chosen if item["folder"] != POTENTIAL or item["name"] not in drafts]

    def add_hints(self, db, topics):
        """New files that may belong together, or to a known topic. Never joined without his click."""
        arrived = {}
        for row in db.execute("SELECT round, MIN(arrived) AS first, MAX(arrived) AS last, COUNT(*) - COUNT(arrived) AS old FROM pieces GROUP BY round"):
            arrived[row["round"]] = row
        groups, known = {}, {}
        for topic in topics.values():
            part = topic["rounds"][0]
            words = {(name.rpartition("/")[0], re.split(r"[_ ]", name.rpartition("/")[2])[0]) for name in (item["name"] for item in part["pieces"])}
            new = (len(topic["rounds"]) == 1 and not part["alone"] and part["last"] is None and part["status"] == "review"
                   and not arrived[part["id"]]["old"])
            for word in words:
                if new and len(words) == 1:
                    groups.setdefault((topic["area"], *word), []).append(topic)
                elif not new:
                    known.setdefault((topic["area"], *word), []).append(topic)
        for key, group in groups.items():
            group.sort(key=lambda topic: arrived[topic["rounds"][0]["id"]]["first"])
            together = []
            for topic in [*group, None]:
                times = topic and arrived[topic["rounds"][0]["id"]]
                if together and (topic is None or times["first"] - arrived[together[-1]["rounds"][0]["id"]]["last"] > TOGETHER_SECONDS):
                    self.add_hint(together, known.get(key, []), title(key[2]))
                    together = []
                if topic:
                    together.append(topic)

    @staticmethod
    def add_hint(together, known, word):
        target = known[0] if len(known) == 1 else None
        if len(together) < 2 and target is None:
            return
        ids = [topic["rounds"][0]["id"] for topic in together]
        for topic in together:
            topic["rounds"][0]["hint"] = {"rounds": ids, "topic": target and target["id"], "name": target["name"] if target else word}

    def add_addresses(self, area, item, files, current, row):
        def address(path):
            # The version makes the browser fetch a file again once it changed.
            return f"/file/{quote(path.relative_to(self.store.files).as_posix())}?v={current[path.name]}"

        item["token"] = library.short_hash(current)
        if area == "art":
            previews = [path for path in files if path.suffix.lower() in library.PREVIEW_TYPES]
            best = min(previews, key=lambda path: library.PREVIEW_TYPES.index(path.suffix.lower()), default=None)
            item["preview"] = address(best) if best else None
            item["file"] = best.name if best else None
        elif area == "music":
            item["preview"] = address(files[0])
            item["file"] = files[0].name
            key = library.small_id(files[0].relative_to(self.store.files).as_posix(), current[files[0].name])
            for field, kind in (("small", "ogg"), ("wave", "json")):
                item[field] = f"/small/{key}.{kind}" if (self.store.small / f"{key}.{kind}").exists() else None
        else:
            about = files[0].parent / "about.json"
            try:
                texts = json.loads(about.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                texts = {}
            item["versions"] = [{"name": path.stem, "about": texts.get(path.stem, ""), "address": address(path)} for path in files]
            item["version"] = row["version"] if row else None

    @staticmethod
    def said(db):
        """Returns {(area, name): [entries, newest first]} without what he took back, and without those that only have marks."""
        said = {}
        for row in db.execute("SELECT * FROM entries WHERE NOT undone AND (rating IS NOT NULL OR comment IS NOT NULL) ORDER BY id DESC"):
            for name in json.loads(row["covers"]):
                said.setdefault((row["area"], name), []).append(row)
        return said

    def history(self, topic):
        """Everything he said about a topic, per round, also about files that are gone."""
        with self.store.lock, self.store.open() as db:
            row = db.execute("SELECT * FROM topics WHERE id = ?", (topic,)).fetchone()
            if row is None:
                raise Refused("This topic is gone. Reload the page.")
            result = []
            for part in db.execute("SELECT * FROM rounds WHERE topic = ? ORDER BY number DESC, id DESC", (topic,)).fetchall():
                names = {piece["name"] for piece in db.execute("SELECT name FROM pieces WHERE round = ?", (part["id"],))}
                lines = []
                for entry in db.execute("SELECT * FROM entries WHERE area = ? AND NOT undone", (row["area"],)):
                    covers = [name for name in json.loads(entry["covers"]) if name in names]
                    if covers:
                        lines.append({"id": entry["id"], "at": entry["at"], "kind": "said", "names": covers, "rating": entry["rating"],
                                      "comment": entry["comment"], "version": entry["version"],
                                      "pictures": self.old_pictures(entry, covers), "marks": self.store.marks.about(db, entry["id"])})
                for event in db.execute("SELECT * FROM events WHERE area = ? AND kind = 'changed'", (row["area"],)):
                    if event["name"] in names:
                        lines.append({"at": event["at"], "kind": "changed", "names": [event["name"]]})
                lines += [{"at": words["at"], "kind": "agent", "names": [], "who": words["who"], "changed": words["changed"], "look": words["look"]}
                          for words in db.execute("SELECT * FROM round_notes WHERE round = ?", (part["id"],))]
                # Entries from before the tracker can lack a time. They are the oldest.
                lines.sort(key=lambda line: (line["at"] or 0, line.get("id", 0)), reverse=True)
                result.append({"id": part["id"], "number": part["number"], "state": part["state"], "names": sorted(names),
                               "lines": self.merge_lines(lines)})
            return {"id": row["id"], "area": row["area"], "name": row["name"], "rounds": result,
                    "kept_since": history.kept_since(self.store.data)}

    @staticmethod
    def old_pictures(entry, names):
        """The files he saw when he said it: [{"name", "files": [{"file", "address", "shows"}]}].
        Songs and films are too big for the history, so this is only for art."""
        if entry["area"] != "art" or not entry["snapshot"] or not entry["seen"]:
            return []
        seen = json.loads(entry["seen"])
        return [{"name": name, "files": [
            {"file": file, "address": f"/old/{entry['id']}?{urlencode({'name': name, 'file': file})}",
             "shows": file.lower().endswith(library.PREVIEW_TYPES)} for file in sorted(seen[name]["files"])]}
            for name in names if name in seen and seen[name]["folder"]]

    def old_file(self, number, name, file):
        """Returns (content, name for a download) of a file as he saw it. Nothing in the address is used as a path:
        it only chooses from what was stored with the entry."""
        with self.store.open() as db:
            entry = db.execute("SELECT * FROM entries WHERE id = ?", (number,)).fetchone()
        seen = json.loads(entry["seen"] or "{}").get(name) if entry and entry["snapshot"] and entry["area"] == "art" else None
        if not seen or not seen["folder"] or file not in seen["files"]:
            return None
        folder = "/".join(filter(None, [library.ROOTS["art"], seen["folder"], name.rpartition("/")[0]]))
        content = history.file_at(self.store.data, entry["snapshot"], f"{folder}/{file}")
        if content is None or str(len(content)) != seen["files"][file].split("-")[0]:
            return None
        stem, dot, kind = file.rpartition(".")
        return content, f"{stem}_{time.strftime('%Y-%m-%d', time.localtime(entry['at']))}{dot}{kind}"

    @staticmethod
    def merge_lines(lines):
        """In the old viewer he rated every file on its own. The same said about several files in one go is one line."""
        merged = []
        for line in lines:
            last = merged[-1] if merged else None
            same = last and all(last.get(key) == line.get(key) for key in ("kind", "rating", "comment", "version"))
            if same and not line.get("pictures") and not line.get("marks") and line["at"] and last["at"] and last["at"] - line["at"] < UNDO_SECONDS and not set(last["names"]) & set(line["names"]):
                last["names"] += line["names"]
            else:
                merged.append(line)
        return merged

    # ---------- What the user says ----------

    def get_round(self, number):
        self.lists()
        if number not in self.rounds:
            raise Refused("This is gone. Reload the page.")
        return self.rounds[number]

    def say(self, number, token, rating=None, comment="", name=None, folder=None, version=None, marks=()):
        """Saves a verdict, a comment, marks on the pictures or all of it, for a whole round or for one file in it.
        Returns the id of the entry."""
        if rating is not None and rating not in RATINGS:
            raise Refused(f"Unknown rating: {rating}")
        if not isinstance(comment, str) or len(comment) > LONGEST_TEXT:
            raise Refused("This comment is too long.")
        comment = comment.strip()
        if rating is None and not comment and not marks:
            raise Refused("Write a comment first.")
        with self.store.lock:
            part = self.get_round(number)
            area = part["area"]
            if name is None:
                targets, newest = self.targets(part["pieces"]), part["token"]
                if not targets and rating is None:
                    # What the game uses can have dozens of files. The comment goes to the main one.
                    targets = [next(item for item in part["pieces"] if item["name"] == part["main"])]
            else:
                targets = [item for item in part["pieces"] if item["name"] == name and item["folder"] == folder]
                newest = targets[0]["token"] if targets else None
                if not targets:
                    raise Refused(f"{name} is no longer there. Reload the page.")
            if token != newest:
                raise Refused("A newer version just arrived. Look at it, then decide.")
            if marks:
                marked = self.store.marks.drafts(marks, area, [item["name"] for item in part["pieces"]] if name is None else [name])
                if rating is None and not comment:
                    targets = [item for item in part["pieces"] if item["name"] in marked]
            # The game loads these files, so a click must never change anything about them.
            if rating and (not targets or any(is_used(item["folder"]) for item in targets)):
                raise Refused("What the game uses can only get comments.")
            if rating and area == "effects" and any(version not in [film["name"] for film in item["versions"]] for item in targets):
                raise Refused(f"There is no version {version}. Reload the page.")
            if rating and area == "art":
                self.check_moves(targets, rating, whole=name is None)
            own = name is not None and len([item for item in part["pieces"] if not is_used(item["folder"])]) > 1
            return self.write(part, targets, rating, comment, version if area == "effects" else None, own, name, marks)

    def check_moves(self, targets, rating, whole):
        target = POTENTIAL if rating == "approved" else DRAFT
        root = self.store.files / "art"
        for item in targets:
            if item["_"]["folder"] == target:
                continue
            for path in item["_"]["paths"]:
                if (root / target / path.relative_to(root / item["_"]["folder"])).exists():
                    way_out = f" To leave it out, give {item['name']} another verdict on its own." if whole and len(targets) > 1 else ""
                    raise Refused(f"Nothing was saved: {target} already has {path.name}.{way_out}")

    def write(self, part, targets, rating, comment, version, own, name, marks=()):
        area, now = part["area"], time.time()
        names = list(dict.fromkeys(item["name"] for item in targets))
        seen = {item["name"]: {"folder": item["_"]["folder"], "files": item["_"]["files"]} for item in targets}
        target = POTENTIAL if rating == "approved" else DRAFT
        with self.store.change() as db:
            before = {"round": part["id"], "state": part["state"], "draft": name or "", "feedback": {}, "folders": {}, "replaced": []}
            for item in targets:
                row = db.execute("SELECT * FROM feedback WHERE area = ? AND name = ?", (area, item["name"])).fetchone()
                before["feedback"][item["name"]] = dict(row) if row else None
                before["folders"][item["name"]] = item["folder"]
                if rating is None and not comment:
                    continue  # Only marks. They have a place of their own
                if rating is None:
                    db.execute("INSERT INTO feedback (area, name, comment) VALUES (?, ?, ?) "
                               "ON CONFLICT (area, name) DO UPDATE SET comment = excluded.comment", (area, item["name"], comment))
                    continue
                files = json.dumps(item["_"]["files"], sort_keys=True)
                db.execute("INSERT OR REPLACE INTO feedback (area, name, comment, rating, rated_at, version, seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (area, item["name"], comment or None, rating, now, version, files))
                if area == "art":
                    self.want_move(db, item["name"], target, files)
            if rating:
                db.execute("UPDATE rounds SET state = 'open', replaced_by = NULL WHERE id = ?", (part["id"],))
            if rating == "approved":
                before["replaced"] = self.replace_older(db, part["topic"], part["id"], only_judged=True)
            db.execute("DELETE FROM drafts WHERE round = ? AND name = ?", (part["id"], name or ""))
            entry = db.execute(
                "INSERT INTO entries (at, area, covers, own, rating, comment, version, seen, snapshot, undo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (now, area, json.dumps(names), own, rating, comment or None, version, json.dumps(seen), history.head(self.store.data),
                 json.dumps(before))).lastrowid
            db.executemany("UPDATE marks SET entry = ? WHERE key = ?", [(entry, key) for key in marks])
            return entry

    @staticmethod
    def want_move(db, name, target, files):
        # Also when it already is in the right place: a sync may be moving it at this moment.
        db.execute("DELETE FROM moves WHERE name = ?", (name,))
        db.execute("INSERT INTO moves (name, target, seen) VALUES (?, ?, ?)", (name, target, files))

    def undo(self, number):
        """Takes back the newest thing he said: the verdict, the place of the files, and the text is back in the box."""
        with self.store.lock, self.store.change() as db:
            entry = db.execute("SELECT * FROM entries WHERE id = ? AND NOT undone", (number,)).fetchone()
            if entry is None or not entry["undo"] or time.time() - entry["at"] > UNDO_SECONDS:
                raise Refused("This can't be undone any more.")
            names = set(json.loads(entry["covers"]))
            for later in db.execute("SELECT covers FROM entries WHERE id > ? AND area = ? AND NOT undone", (number, entry["area"])):
                if names & set(json.loads(later["covers"])):
                    raise Refused("You said something newer about this, so it can't be undone.")
            before, seen = json.loads(entry["undo"]), json.loads(entry["seen"])
            for name, row in before["feedback"].items():
                db.execute("DELETE FROM feedback WHERE area = ? AND name = ?", (entry["area"], name))
                if row:
                    db.execute("INSERT INTO feedback (area, name, comment, rating, rated_at, version, seen) "
                               "VALUES (:area, :name, :comment, :rating, :rated_at, :version, :seen)", row)
                if entry["rating"] and entry["area"] == "art":
                    # A new wish with a new id: if a sync just moved the files, the next one brings all of them back
                    self.want_move(db, name, before["folders"][name], json.dumps(seen[name]["files"], sort_keys=True))
            if entry["rating"]:
                db.execute("UPDATE rounds SET state = ? WHERE id = ?", (before["state"], before["round"]))
            for part in before["replaced"]:
                db.execute("UPDATE rounds SET state = 'open', replaced_by = NULL WHERE id = ? AND replaced_by = ?", (part, before["round"]))
            db.execute("UPDATE entries SET undone = 1 WHERE id = ?", (number,))
            db.execute("UPDATE marks SET entry = NULL WHERE entry = ?", (number,))  # Drafts again
            if entry["comment"]:
                row = db.execute("SELECT text FROM drafts WHERE round = ? AND name = ?", (before["round"], before["draft"])).fetchone()
                text = "\n".join(filter(None, [entry["comment"], row and row["text"]]))
                db.execute("INSERT OR REPLACE INTO drafts VALUES (?, ?, ?)", (before["round"], before["draft"], text))

    def save_draft(self, number, name, text):
        if not isinstance(text, str) or len(text) > LONGEST_TEXT or not isinstance(name, str):
            raise Refused("This comment is too long.")
        with self.store.lock:
            self.get_round(number)
            with self.store.open() as db:
                if text.strip():
                    db.execute("INSERT OR REPLACE INTO drafts VALUES (?, ?, ?)", (number, name, text))
                else:
                    db.execute("DELETE FROM drafts WHERE round = ? AND name = ?", (number, name))

    # ---------- Sorting by hand ----------

    def set_state(self, number, state):
        if state not in ("open", "aside"):
            raise Refused(f"Unknown state: {state}")
        with self.store.lock:
            self.get_round(number)
            with self.store.change() as db:
                db.execute("UPDATE rounds SET state = ?, replaced_by = NULL WHERE id = ?", (state, number))

    def rename(self, topic, name):
        name = " ".join(str(name).split())
        if not 0 < len(name) <= 80:
            raise Refused("A name needs 1 to 80 letters.")
        with self.store.change() as db:
            db.execute("UPDATE topics SET name = ? WHERE id = ?", (name, topic))

    def set_main(self, number, name):
        with self.store.lock:
            if name not in [item["name"] for item in self.get_round(number)["pieces"]]:
                raise Refused(f"{name} is no longer there. Reload the page.")
            with self.store.change() as db:
                db.execute("UPDATE rounds SET main = ? WHERE id = ?", (name, number))

    def leave_alone(self, numbers):
        """He said no to a hint."""
        with self.store.change() as db:
            for number in numbers:
                db.execute("UPDATE rounds SET alone = 1 WHERE id = ?", (number,))

    def join(self, numbers, topic=None, name=None):
        """Makes one round out of several. With a topic, that round becomes the newest one of the topic."""
        with self.store.lock:
            parts = [self.get_round(number) for number in dict.fromkeys(numbers)]
            if not parts or len({part["area"] for part in parts}) > 1:
                raise Refused("Only things of the same kind can be joined.")
            with self.store.change() as db:
                first = parts[0]
                if topic is not None:
                    row = db.execute("SELECT * FROM topics WHERE id = ?", (topic,)).fetchone()
                    if row is None or row["area"] != first["area"]:
                        raise Refused("This topic is gone. Reload the page.")
                    if any(part["topic"] == topic for part in parts):
                        raise Refused("It already belongs to this topic.")
                    highest = db.execute("SELECT MAX(number) FROM rounds WHERE topic = ?", (topic,)).fetchone()[0]
                    db.execute("UPDATE rounds SET topic = ?, number = ? WHERE id = ?", (topic, highest + 1, first["id"]))
                for part in parts[1:]:
                    db.execute("UPDATE pieces SET round = ? WHERE round = ?", (first["id"], part["id"]))
                    self.move_drafts(db, part["id"], first["id"])
                    db.execute("UPDATE rounds SET replaced_by = ? WHERE replaced_by = ?", (first["id"], part["id"]))
                    self.store.closing.copy_links(db, part["id"], first["id"])
                    db.execute("DELETE FROM rounds WHERE id = ?", (part["id"],))
                self.keep_exceptions(db, first["id"])
                db.execute("UPDATE rounds SET alone = 1 WHERE id = ?", (first["id"],))  # Sorted by hand now
                if topic is not None:
                    self.replace_older(db, topic, first["id"])
                elif name:
                    db.execute("UPDATE topics SET name = ? WHERE id = ?", (str(name)[:80], first["topic"]))
                self.remove_empty_topics(db)
            return first["id"]

    def split(self, number, names, name):
        """Takes files out of a round into a topic of their own."""
        with self.store.lock:
            part = self.get_round(number)
            there = {item["name"] for item in part["pieces"]}
            if not names or not set(names) < there:
                raise Refused("Choose some of the files, but not all.")
            with self.store.change() as db:
                new = self.new_round(db, self.new_topic(db, part["area"], name or title(min(names, key=len))), 1)
                db.execute("UPDATE rounds SET alone = 1 WHERE id = ?", (new,))
                self.store.closing.copy_links(db, number, new)
                for piece in names:
                    db.execute("UPDATE pieces SET round = ? WHERE area = ? AND name = ?", (new, part["area"], piece))
            return new

    @staticmethod
    def move_drafts(db, old, new):
        for row in db.execute("SELECT * FROM drafts WHERE round = ?", (old,)).fetchall():
            there = db.execute("SELECT text FROM drafts WHERE round = ? AND name = ?", (new, row["name"])).fetchone()
            text = "\n".join(filter(None, [there and there["text"], row["text"]]))
            db.execute("INSERT OR REPLACE INTO drafts VALUES (?, ?, ?)", (new, row["name"], text))
        db.execute("DELETE FROM drafts WHERE round = ?", (old,))

    @staticmethod
    def new_topic(db, area, name):
        return db.execute("INSERT INTO topics (area, name) VALUES (?, ?)", (area, name)).lastrowid

    @staticmethod
    def new_round(db, topic, number):
        return db.execute("INSERT INTO rounds (topic, number) VALUES (?, ?)", (topic, number)).lastrowid

    def remove_empty_topics(self, db):
        db.execute("DELETE FROM topics WHERE id NOT IN (SELECT topic FROM rounds)")
        self.store.closing.forget_gone(db)

    def keep_exceptions(self, db, number):
        """Files joined from several verdicts: the most common one is the verdict of the round, the others stay exceptions."""
        area = db.execute("SELECT area FROM rounds JOIN topics ON topics.id = topic WHERE rounds.id = ?", (number,)).fetchone()["area"]
        said, newest = self.said(db), {}
        for row in db.execute("SELECT name FROM pieces WHERE round = ? AND files != '{}'", (number,)):
            entry = next((entry for entry in said.get((area, row["name"]), ()) if entry["rating"]), None)
            if entry:
                newest[row["name"]] = entry
        if newest:
            common = Counter(entry["rating"] for entry in newest.values()).most_common(1)[0][0]
            for entry in newest.values():
                if entry["rating"] != common:
                    db.execute("UPDATE entries SET own = 1 WHERE id = ?", (entry["id"],))

    def replace_older(self, db, topic, newest, only_judged=False):
        """Older rounds that wait or need work leave the lists. Approved ones and what the game uses never do.
        only_judged: nobody said that the new round takes their place, so what he hasn't judged stays."""
        replaced = [number for number in self.outdated(db, topic, newest) if not (only_judged and self.is_unjudged(db, number))]
        db.executemany("UPDATE rounds SET state = 'replaced', replaced_by = ? WHERE id = ?", [(newest, number) for number in replaced])
        return replaced

    def outdated(self, db, topic, newest):
        """The open rounds a newer one can replace."""
        limit = db.execute("SELECT number FROM rounds WHERE id = ?", (newest,)).fetchone()["number"]
        area = db.execute("SELECT area FROM topics WHERE id = ?", (topic,)).fetchone()["area"]
        found = library.FIND[area](self.store.files)
        outdated = []
        for part in db.execute("SELECT id FROM rounds WHERE topic = ? AND number < ? AND state = 'open'", (topic, limit)).fetchall():
            names = [row["name"] for row in db.execute("SELECT name FROM pieces WHERE round = ?", (part["id"],))]
            ratings = {name: (db.execute("SELECT rating FROM feedback WHERE area = ? AND name = ?", (area, name)).fetchone() or [None])[0] for name in names}
            kept = "approved" in ratings.values() or any((folder, name) in found for name in names for folder in (POTENTIAL, IN_USE, IN_GAME))
            if not kept and any(rating != "discard" for rating in ratings.values()):
                outdated.append(part["id"])
        return outdated

    @staticmethod
    def is_unjudged(db, number):
        """True if he said nothing yet about one of the files, exactly as it is now."""
        area = db.execute("SELECT area FROM rounds JOIN topics ON topics.id = topic WHERE rounds.id = ?", (number,)).fetchone()["area"]
        left = {row["name"]: json.loads(row["files"]) for row in db.execute("SELECT name, files FROM pieces WHERE round = ? AND files != '{}'", (number,))}
        marked = {(row["entry"], row["name"]) for row in db.execute("SELECT entry, name FROM marks WHERE area = ? AND entry IS NOT NULL", (area,))}
        for entry in db.execute("SELECT * FROM entries WHERE area = ? AND NOT undone", (area,)):
            seen = json.loads(entry["seen"] or "{}")
            for name in left.keys() & set(json.loads(entry["covers"])):
                said = entry["rating"] or entry["comment"] or (entry["id"], name) in marked
                if said and (name not in seen or library.is_seen(left[name], seen[name]["files"])):
                    del left[name]
        return bool(left)

    def name_round(self, area, topic, title, names, who, changed, look, tasks=()):
        """An agent says which round files belong to. Returns what was done as text.
        Never touches what he judged or sorted by hand."""
        with self.store.lock, self.store.change() as db:
            places = {row["name"]: row for row in db.execute(
                "SELECT pieces.name, pieces.round, rounds.topic, rounds.alone FROM pieces JOIN rounds ON rounds.id = pieces.round WHERE area = ?", (area,))}
            full = []
            for name in names:
                same = [known for known in places if known.rpartition("/")[2] == name]  # Without its folder it must be clear which one is meant
                if name not in places and len(same) > 1:
                    raise Refused(f"Several files are called {name}. Write them with their folder.")
                full.append(same[0] if name not in places and same else name)
            there = {name: places[name] for name in full if name in places}
            rounds = {row["round"] for row in there.values()}
            if topic is not None and len(rounds) == 1 and len(there) == len(full) and next(iter(there.values()))["topic"] == topic:
                # A rework under the same names, or a round that was recognised by its names: only the words are new
                part, text = rounds.pop(), "The files belong to this round already, so only your words were saved."
            else:
                said = self.said(db)
                for name, row in there.items():
                    if said.get((area, name)):
                        raise Refused(f"The user has judged {name} already. For a new attempt use new file names.")
                    if row["alone"]:
                        raise Refused(f"The user has sorted {name} by hand.")
                if topic is None:
                    topic = self.new_topic(db, area, title)
                highest = db.execute("SELECT MAX(number) FROM rounds WHERE topic = ?", (topic,)).fetchone()[0] or 0
                wanted = {split_name(name)[1] for name in full}
                number = wanted.pop() if len(wanted) == 1 else None
                part = self.new_round(db, topic, number if number and number > highest else highest + 1)
                for name in full:
                    if name in there:
                        self.move_drafts(db, there[name]["round"], part)
                        db.execute("UPDATE pieces SET round = ? WHERE area = ? AND name = ?", (part, area, name))
                    else:
                        db.execute("INSERT OR REPLACE INTO namings VALUES (?, ?, ?)", (area, name, part))
                for older in rounds:
                    self.store.closing.copy_links(db, older, part)
                unjudged = [older for older in self.outdated(db, topic, part) if self.is_unjudged(db, older)]
                if there:
                    self.replace_older(db, topic, part)
                db.execute("DELETE FROM rounds WHERE id NOT IN (SELECT round FROM pieces) AND id NOT IN (SELECT round FROM namings)")
                self.remove_empty_topics(db)
                waiting = len(full) - len(there)
                text = f"{len(there)} files are in the round." + (f" {waiting} haven't arrived yet and join it when they do." if waiting else "")
                for older in unjudged:
                    number = db.execute("SELECT number FROM rounds WHERE id = ?", (older,)).fetchone()["number"]
                    text += f" He hasn't judged all of round {number}, and the new one takes its place. Name files that belong together in one call."
            db.execute("INSERT INTO round_notes (round, at, who, changed, look) VALUES (?, ?, ?, ?, ?)", (part, time.time(), who, changed, look))
            for task in tasks:
                self.store.closing.link_in(db, task, [part], [], who)
            linked = [f"#{row['note']}" for row in db.execute("SELECT note FROM links WHERE kind = 'round' AND target = ? ORDER BY note", (part,))]
            earlier = [f"#{row['note']}" for row in db.execute(
                "SELECT DISTINCT note FROM links JOIN rounds ON rounds.id = target JOIN notes ON notes.id = note WHERE links.kind = 'round' AND rounds.topic = "
                "(SELECT topic FROM rounds WHERE id = ?) AND notes.state NOT IN ('done', 'dropped') ORDER BY note", (part,))]
            text += f" It belongs to {', '.join(linked)}." if linked else " It belongs to no task." + (f" Earlier rounds belong to {', '.join(earlier)}." if earlier else "")
            row = db.execute("SELECT rounds.number, topics.name FROM rounds JOIN topics ON topics.id = topic WHERE rounds.id = ?", (part,)).fetchone()
            return f"{row['name']}, round {row['number']}. {text}"

    # ---------- New and changed files, after a sync ----------

    def settle(self, db, group=True):
        """Gives every new file a topic and a round, and notices reworks of known files."""
        first = db.execute("SELECT 1 FROM pieces").fetchone() is None
        now = None if first else time.time()
        for area, find in library.FIND.items():
            current = {}
            for (folder, name), files in find(self.store.files).items():
                there = current.setdefault(name, {})
                if not is_used(folder):
                    there.update(library.signatures(files))
            known = {row["name"]: row for row in db.execute("SELECT * FROM pieces WHERE area = ?", (area,))}
            for name, files in current.items():
                if name in known:
                    self.notice_change(db, area, known[name], files)
            for name in sorted(set(current) - set(known)):
                part = self.named_round(db, area, name) or (self.find_round(db, area, name, first) if group else None)
                if part is None:
                    number = split_name(name)[1]
                    part = self.new_round(db, self.new_topic(db, area, title(split_name(name)[0] if group else name)), (number or 1) if group else 1)
                db.execute("INSERT INTO pieces (area, name, round, arrived, files) VALUES (?, ?, ?, ?, ?)",
                           (area, name, part, now, json.dumps(current[name])))
                if not first:
                    self.store.log(db, "arrived", area, name, {"round": part})
        for row in db.execute("SELECT area, name FROM feedback EXCEPT SELECT area, name FROM pieces").fetchall():
            # Its files are gone. The rating stays, and nothing is shown.
            part = self.new_round(db, self.new_topic(db, row["area"], title(row["name"])), 1)
            db.execute("INSERT INTO pieces (area, name, round) VALUES (?, ?, ?)", (row["area"], row["name"], part))

    def notice_change(self, db, area, piece, files):
        if not files:
            return  # Only in the game now
        before = json.loads(piece["files"])
        if files == before:
            return
        db.execute("UPDATE pieces SET files = ? WHERE area = ? AND name = ?", (json.dumps(files), area, piece["name"]))
        if before and not library.is_seen(files, before):
            self.store.log(db, "changed", area, piece["name"], {"before": before, "after": files})
            # A rework is a new attempt, also of something that was put aside
            db.execute("UPDATE rounds SET state = 'open', replaced_by = NULL WHERE id = ?", (piece["round"],))

    def named_round(self, db, area, name):
        """An agent's word counts more than the name."""
        row = db.execute("SELECT namings.*, rounds.topic FROM namings JOIN rounds ON rounds.id = namings.round WHERE area = ? AND name IN (?, ?) "
                         "ORDER BY LENGTH(name) DESC", (area, name, name.rpartition("/")[2])).fetchone()
        if row is None:
            return None
        db.execute("DELETE FROM namings WHERE area = ? AND name = ?", (area, row["name"]))
        self.replace_older(db, row["topic"], row["round"])
        return row["round"]

    def find_round(self, db, area, name, first):
        """Only an exact match counts: the same name except for the number of the round.
        first: of a collection that existed before the tracker, only the newest rounds wait for him."""
        prefix, number = split_name(name)
        if number is None:
            return None
        known = [(*split_name(row["name"]), row) for row in db.execute(
            "SELECT pieces.name, rounds.* FROM pieces JOIN rounds ON rounds.id = pieces.round WHERE area = ?", (area,))]
        same = [(found or 1, row) for start, found, row in known if start == prefix]
        if len({row["topic"] for _, row in same}) != 1:
            return None
        topic = same[0][1]["topic"]
        there = next((row["id"] for found, row in same if found == number), None)
        if there is None:
            # Files that were in one round before stay together, also if the topic counts differently or one comes later
            before = {row["id"] for _, row in same}
            together = {start for start, _, row in known if row["id"] in before}
            there = next((row["id"] for start, found, row in known if start in together and found == number
                          and row["id"] not in before and row["topic"] == topic and row["state"] == "open" and not row["alone"]), None)
        if there:
            db.execute("UPDATE rounds SET state = 'open', replaced_by = NULL WHERE id = ?", (there,))  # A new file is never hidden
            return there
        highest = db.execute("SELECT MAX(number) FROM rounds WHERE topic = ?", (topic,)).fetchone()[0]
        taken = db.execute("SELECT 1 FROM rounds WHERE topic = ? AND number = ?", (topic, number)).fetchone()
        if taken or any(found != row["number"] for found, row in same):
            number = highest + 1  # The topic counts differently than the names of these files
        part = self.new_round(db, topic, number)
        if number > highest:
            self.replace_older(db, topic, part, only_judged=not first)
        return part

    def not_adopted(self, db):
        """Yields the ratings and comments that have no entry: (row, its rating is new, its comment goes on its own)."""
        said = self.said(db)
        for row in db.execute("SELECT * FROM feedback ORDER BY rated_at").fetchall():
            entries = said.get((row["area"], row["name"]), [])
            rated = next((entry for entry in entries if entry["rating"]), None)
            new_rating = bool(row["rating"]) and (rated is None or rated["at"] != row["rated_at"])
            new_comment = bool(row["comment"]) and (not entries or entries[0]["comment"] != row["comment"])
            if new_rating or new_comment:
                yield row, new_rating, bool(entries)

    def adopt(self, db):
        """Makes entries of ratings that came from the old viewer or from an older version of the tracker."""
        for row, new_rating, later in list(self.not_adopted(db)):
            seen = json.dumps({row["name"]: {"folder": None, "files": json.loads(row["seen"])}}) if row["seen"] and new_rating else None
            at = row["rated_at"] if new_rating else time.time() if later else None
            self.add_entry(db, row["area"], row["name"], at, row["rating"] if new_rating else None, row["comment"],
                           row["version"] if new_rating else None, seen)

    @staticmethod
    def add_entry(db, area, name, at, rating, comment, version=None, seen=None):
        db.execute("INSERT INTO entries (at, area, covers, rating, comment, version, seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (at, area, json.dumps([name]), rating, comment, version, seen))

    def import_earlier(self, db, area, name, entry):
        """The feedback.json files also hold earlier comments. They are needed if the database was lost."""
        for line in reversed(entry.get("earlier", [])):
            self.add_entry(db, area, name, line.get("rated_at"), line.get("rating"), line.get("comment"))
        if "commented_at" in entry:
            rated = [line for line in entry.get("earlier", []) if line.get("rated_at") == entry["rated_at"]]
            if not rated:
                self.add_entry(db, area, name, entry["rated_at"], entry["rating"], None, entry.get("version"))
            self.add_entry(db, area, name, entry["commented_at"], None, entry["comment"])

    # ---------- What the game's agents read ----------

    def add_earlier(self, db, feedback):
        """Adds earlier comments, and when a comment is newer than the rating."""
        said = self.said(db)
        for area, entries in feedback.items():
            for name, value in entries.items():
                lines = said.get((area, name), [])
                if lines and lines[0]["rating"] is None and lines[0]["at"] and "rated_at" in value["entry"]:
                    value["entry"]["commented_at"] = lines[0]["at"]
                # A comment without a verdict doesn't make the verdict before it an earlier one
                rated = next((line["id"] for line in lines if line["rating"]), None)
                earlier = [line for line in lines[1:] if line["id"] != rated or line["comment"]]
                if earlier:
                    value["entry"]["earlier"] = [
                        {key: line[source] for key, source in (("comment", "comment"), ("rating", "rating"), ("rated_at", "at")) if line[source] is not None}
                        for line in earlier[:KEPT_EARLIER]]

    # ---------- The one-time tidy-up ----------

    def tidy(self, plan, trial):
        """plan: {area: [{"topic": name, "rounds": [{"files": [...], "state": ..., "main": ..., "number": ...}]}]}, oldest round first.
        Changes no verdict and moves no file. Returns what it does as lines of text."""
        lines, used = [], set()
        with self.store.lock:
            self.lists()
            with self.store.change(keep=not trial) as db:
                for area, topics in plan.items():
                    known = {row["name"] for row in db.execute("SELECT name FROM pieces WHERE area = ?", (area,))}
                    for wanted in topics:
                        topic, parts = self.new_topic(db, area, wanted["topic"]), []
                        lines.append(f"{area}: {wanted['topic']}")
                        for number, part in enumerate(wanted["rounds"], 1):
                            for name in part["files"]:
                                if name not in known or (area, name) in used:
                                    raise Refused(f"{area}/{name} is unknown or listed twice. Nothing was changed.")
                                used.add((area, name))
                            number = part.get("number", number)
                            new = self.new_round(db, topic, number)
                            parts.append(new)
                            db.executemany("UPDATE pieces SET round = ? WHERE area = ? AND name = ?", [(new, area, name) for name in part["files"]])
                            state = part.get("state", "open")
                            if state not in ("open", "replaced", "aside") or part.get("main", part["files"][0]) not in part["files"]:
                                raise Refused(f"Round {number} of {wanted['topic']} is wrong. Nothing was changed.")
                            db.execute("UPDATE rounds SET state = ?, main = ?, alone = 1 WHERE id = ?", (state, part.get("main"), new))
                            self.keep_exceptions(db, new)
                            lines.append(f"  {number}. {state}: {', '.join(part['files'])}")
                        for new in parts[:-1]:
                            db.execute("UPDATE rounds SET replaced_by = ? WHERE id = ? AND state = 'replaced'", (parts[-1], new))
                db.execute("DELETE FROM rounds WHERE id NOT IN (SELECT round FROM pieces) AND id NOT IN (SELECT round FROM namings)")
                self.remove_empty_topics(db)
        return lines
