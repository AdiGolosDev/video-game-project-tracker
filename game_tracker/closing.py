"""What belongs to a task, and what happens to it when the task is done.

Rounds and marks are linked to a task or phase. When it is done, what was only for it is cleaned up: rounds that
still wait or need work are put aside, and open marks are closed. Nothing is deleted, no file moves, and no verdict
is made up. When the task is opened again, all of that comes back.
"""

import json
import re
import time

from game_tracker.library import IN_GAME, IN_USE, POTENTIAL
from game_tracker.review import Refused

TABLES = """
CREATE TABLE IF NOT EXISTS links (
    note INTEGER NOT NULL, kind TEXT NOT NULL, target INTEGER NOT NULL, -- kind: round or mark
    who TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (note, kind, target)
);
CREATE TABLE IF NOT EXISTS closings (
    id INTEGER PRIMARY KEY, note INTEGER NOT NULL, at REAL NOT NULL, who TEXT NOT NULL,
    line INTEGER NOT NULL, -- In note_log
    words TEXT, place TEXT, -- What the agent says he wrote, and where the tracker found that. Empty: he did it himself
    before TEXT NOT NULL, -- The state of the task before, and what he should have done
    rounds TEXT NOT NULL, marks TEXT NOT NULL, unseen TEXT NOT NULL, -- Put aside, closed, and what he hadn't judged of it
    reopened REAL
);
-- What an agent was told before it closes something he hasn't judged
CREATE TABLE IF NOT EXISTS closing_warnings (note INTEGER NOT NULL, who TEXT NOT NULL, about TEXT NOT NULL, PRIMARY KEY (note, who));
"""
KINDS = ("task", "phase")
OPEN = ("todo", "doing", "waiting", "planned", "built")
SHORTEST_FOUND = 3  # Words. "ok" stands everywhere


def words_of(text):
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


class Closing:
    def __init__(self, store):
        self.store = store

    # ---------- Links ----------

    def link(self, note, rounds=(), marks=(), who="user"):
        """Returns how many links are new."""
        if not all(isinstance(numbers, (list, tuple)) for numbers in (rounds, marks)) or not all(isinstance(number, int) for number in (note, *rounds, *marks)):
            raise Refused("This can't be saved.")
        with self.store.change(revision=False) as db:
            return self.link_in(db, note, rounds, marks, who)

    def link_in(self, db, note, rounds, marks, who):
        row = db.execute("SELECT kind FROM notes WHERE id = ?", (note,)).fetchone()
        if row is None or row["kind"] not in KINDS:
            raise Refused(f"#{note} isn't a task or phase.")
        for number in rounds:
            if not db.execute("SELECT 1 FROM rounds WHERE id = ?", (number,)).fetchone():
                raise Refused("This round is gone. Reload the page.")
        for number in marks:
            if not db.execute("SELECT 1 FROM marks WHERE id = ? AND entry IS NOT NULL", (number,)).fetchone():
                raise Refused(f"There is no mark {number}.")
        now = time.time()
        wanted = [(note, kind, number, who, now) for kind, numbers in (("round", rounds), ("mark", marks)) for number in numbers]
        return sum(db.execute("INSERT OR IGNORE INTO links VALUES (?, ?, ?, ?, ?)", values).rowcount for values in wanted)

    def unlink(self, note, kind, target):
        with self.store.change(revision=False) as db:
            db.execute("DELETE FROM links WHERE note = ? AND kind = ? AND target = ?", (note, kind, target))

    @staticmethod
    def copy_links(db, old, new):
        """Files went from one round into another. What the old one was for, the new one is for, too."""
        db.execute("INSERT OR IGNORE INTO links SELECT note, kind, ?, who, at FROM links WHERE kind = 'round' AND target = ?", (new, old))

    @staticmethod
    def forget_gone(db):
        """SQLite gives the number of a deleted round to a new one, so its links must go with it."""
        db.execute("DELETE FROM links WHERE kind = 'round' AND target NOT IN (SELECT id FROM rounds)")

    def catch_up(self, db):
        """An older version may have run, which doesn't know links and closings."""
        self.forget_gone(db)
        for row in db.execute("SELECT note FROM closings JOIN notes ON notes.id = note WHERE reopened IS NULL AND state != 'done'").fetchall():
            self.restore(db, row["note"])

    def for_page(self):
        """{note: {links, what closing it would do, how it was closed}} for everything that has links or was closed here."""
        with self.store.open() as db:
            shown = {}
            for row in db.execute("SELECT * FROM links ORDER BY kind DESC, target"):
                shown.setdefault(row["note"], dict(rounds=[], marks=[], unseen=[], cleans=[0, 0], closed=None))[f"{row['kind']}s"].append(row["target"])
            for note, entry in shown.items():
                plan = self.plan(db, note)
                entry |= {"unseen": [text for _, text in plan["unseen"]], "cleans": [len(plan["rounds"]), len(plan["marks"])]}
            for row in db.execute("SELECT * FROM closings WHERE reopened IS NULL ORDER BY id"):
                shown.setdefault(row["note"], dict(rounds=[], marks=[], unseen=[], cleans=[0, 0], closed=None))["closed"] = {
                    "who": row["who"], "at": row["at"], "words": row["words"], "place": row["place"], "unseen": [text for _, text in json.loads(row["unseen"])],
                    "rounds": len(json.loads(row["rounds"])), "marks": len(json.loads(row["marks"]))}
            return shown

    # ---------- Done ----------

    def plan(self, db, note):
        """What closing this task does: {"rounds": put aside, "marks": closed, "unseen": [[what exactly, as text]] he hasn't judged}."""
        self.store.review.lists()
        linked = {(row["kind"], row["target"]) for row in db.execute("SELECT kind, target FROM links WHERE note = ?", (note,))}
        # What also belongs to something that is still open stays as it is
        shared = {(row["kind"], row["target"]) for row in db.execute(
            f"SELECT links.kind, target FROM links JOIN notes ON notes.id = note WHERE note != ? AND notes.kind IN ('task', 'phase') AND state IN ({', '.join('?' * len(OPEN))})",
            (note, *OPEN))}
        result = {"rounds": [], "marks": [], "unseen": []}
        for kind, target in sorted(linked - shared):
            if kind == "round":
                part = self.store.review.rounds.get(target)
                if part is None or part["state"] != "open":
                    continue
                needs = sorted((item["name"], item["token"]) for item in part["pieces"] if item["needs"])
                if needs:
                    topic = db.execute("SELECT name FROM topics WHERE id = ?", (part["topic"],)).fetchone()["name"]
                    result["unseen"].append([["round", target, needs], f"{topic}, round {part['number']}: {len(needs)} of {len(part['pieces'])} files without a verdict"])
                # Putting aside is for a whole round. One with something approved in it stays
                kept = any(item["rating"] == "approved" or item["folder"] in (POTENTIAL, IN_USE, IN_GAME) for item in part["pieces"])
                if not kept and part["status"] != "discard":
                    result["rounds"].append(target)
            else:
                row = db.execute("SELECT * FROM marks WHERE id = ? AND entry IS NOT NULL", (target,)).fetchone()
                if row and not self.store.marks.is_closed(self.store.marks.logs(db).get(target, [])):
                    result["marks"].append(target)
                    result["unseen"].append([["mark", target], f"mark {target} on {row['name']}: open" + (f", \"{' '.join(row['words'].split())[:120]}\"" if row["words"] else "")])
        return result

    def close(self, note, who, words, anyway=False):
        """An agent closes a task or phase with his words. Refuses if he hasn't judged something of it, until the agent was told so."""
        if not words_of(words):
            raise Refused("His words are missing.")
        warning = None
        with self.store.lock, self.store.change(revision=False) as db:
            row = db.execute("SELECT * FROM notes WHERE id = ?", (note,)).fetchone()
            if row is None or row["kind"] not in KINDS:
                raise Refused(f"#{note} isn't a task or phase. Only the user closes anything else.")
            if row["state"] not in OPEN:
                raise Refused(f"#{note} is {row['state']} already.")
            plan = self.plan(db, note)
            about = json.dumps([what for what, _ in plan["unseen"]])
            known = db.execute("SELECT about FROM closing_warnings WHERE note = ? AND who = ?", (note, who)).fetchone()
            if plan["unseen"] and not (anyway and known and known["about"] == about):
                db.execute("INSERT OR REPLACE INTO closing_warnings VALUES (?, ?, ?)", (note, who, about))
                warning = plan["unseen"]
            else:
                db.execute("DELETE FROM closing_warnings WHERE note = ?", (note,))
                self.store.notes.change_in(db, note, {"state": "done"}, who, words=words)
        if warning:
            # One line, because agent.py shows only the last one of an error
            raise Refused(
                f"NOT closed. This belongs to #{note}, and he hasn't judged it: {'; '.join(text for _, text in warning)}. "
                "Ask him about it. If he says it can be closed like this, send the same command again with --anyway."
                + (" The list has changed since you were told, so --anyway didn't count." if anyway and known else
                   " --anyway only counts after you have seen this list." if anyway else ""))
        return plan

    def clean(self, db, before, line, who, words=None):
        """The task is done now, in this transaction. Called by Notes.save, whoever did it."""
        plan = self.plan(db, before["id"])
        for number in plan["rounds"]:
            db.execute("UPDATE rounds SET state = 'aside' WHERE id = ?", (number,))
        if plan["rounds"]:
            self.store.changed(db)
        db.execute("INSERT INTO closings (note, line, at, who, words, place, before, rounds, marks, unseen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (before["id"], line, time.time(), who, words, self.find(db, words) if words else None,
                    json.dumps({key: before[key] for key in ("state", "need", "answer")}), json.dumps(plan["rounds"]), json.dumps(plan["marks"]), json.dumps(plan["unseen"])))

    def restore(self, db, note):
        """The task is open again: what its closing changed comes back, except what he changed himself since."""
        row = db.execute("SELECT * FROM closings WHERE note = ? AND reopened IS NULL ORDER BY id DESC", (note,)).fetchone()
        if row is None:
            return
        rounds = json.loads(row["rounds"])
        db.executemany("UPDATE rounds SET state = 'open' WHERE id = ? AND state = 'aside'", [(number,) for number in rounds])
        if rounds:
            self.store.changed(db)
        db.execute("UPDATE closings SET reopened = ? WHERE note = ? AND reopened IS NULL", (time.time(), note))

    def reopen(self, number):
        """One tap: the task is as it was before, with what he should do."""
        with self.store.change(revision=False) as db:
            row = db.execute("SELECT closings.before, notes.state FROM closings JOIN notes ON notes.id = note WHERE note = ? AND reopened IS NULL ORDER BY closings.id DESC", (number,)).fetchone()
            if row is None or row["state"] != "done":
                raise Refused("This is open again already. Reload the page.")
            return self.store.notes.change_in(db, number, json.loads(row["before"]), "user")

    @staticmethod
    def closed_marks(db):
        """{mark: a line for its log}. They come from the closings, so opening the task again is enough to bring them back."""
        lines = {}
        for row in db.execute("SELECT * FROM closings WHERE reopened IS NULL ORDER BY id"):
            for number in json.loads(row["marks"]):
                lines[number] = {"id": 0, "at": row["at"], "who": row["who"], "kind": "closed", "words": f"with #{row['note']}", "name": None, "version": None, "frame": None, "content": None}
        return lines

    @staticmethod
    def find(db, words):
        """Where in the tracker he wrote this, or None. That proves nothing, but he sees where to look."""
        wanted = words_of(words)
        if len(wanted.split()) < SHORTEST_FOUND:
            return None
        found = []
        for row in db.execute("SELECT at, comment, covers FROM entries WHERE NOT undone AND comment IS NOT NULL AND at IS NOT NULL"):
            found.append((row["at"], row["comment"], f"his comment on {', '.join(json.loads(row['covers'])[:1])}"))
        for row in db.execute("SELECT entries.at, marks.id, words FROM marks JOIN entries ON entries.id = entry"):
            found.append((row["at"], row["words"], f"his mark {row['id']}"))
        for row in db.execute("SELECT at, note, after FROM note_log WHERE who = 'user' AND NOT undone"):
            after = json.loads(row["after"])
            found += [(row["at"], after.get(field), f"what he wrote in #{row['note']}") for field in ("title", "text", "answer")]
        places = [(at, place) for at, text, place in found if f" {wanted} " in f" {words_of(text)} "]
        if not places:
            return None
        at, place = max(places)
        return f"{place}, {time.strftime('%d %b', time.localtime(at)).lstrip('0')}"

    # ---------- Links for what was there before ----------

    def import_links(self, plan, trial):
        """plan: [{"task": 12, "topics": [{"topic": "Dragon", "area": "art", "rounds": [1, 2]}], "marks": [3]}]. Without rounds: the newest one."""
        lines = []
        with self.store.change(keep=not trial, revision=False) as db:
            for entry in plan:
                rounds, names = [], []
                for wanted in entry.get("topics", []):
                    found = db.execute("SELECT id FROM topics WHERE name = ? AND area = ?", (wanted["topic"], wanted.get("area", "art"))).fetchall()
                    if len(found) != 1:
                        raise Refused(f"There are {len(found)} topics called {wanted['topic']}. Nothing was changed.")
                    there = {row["number"]: row["id"] for row in db.execute("SELECT id, number FROM rounds WHERE topic = ? ORDER BY number", (found[0]["id"],))}
                    for number in wanted.get("rounds") or [max(there)]:
                        if number not in there:
                            raise Refused(f"{wanted['topic']} has no round {number}. Nothing was changed.")
                        rounds.append(there[number])
                        names.append(f"{wanted['topic']} round {number}")
                new = self.link_in(db, entry["task"], rounds, entry.get("marks", []), "import")
                title = db.execute("SELECT title FROM notes WHERE id = ?", (entry["task"],)).fetchone()["title"]
                lines.append(f"#{entry['task']} {title}: {', '.join([*names, *(f'mark {number}' for number in entry.get('marks', []))])} ({new} new)")
        return [*lines, "This was only a trial. Nothing was changed." if trial else "Saved."]
