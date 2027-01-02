"""What happened, day by day: verdicts, comments, new files, tasks, ideas and the game's code.

It only reads what is stored anyway. Busy days are summed up: one line per topic, task and merge.
Days follow the clock of the server.
"""

import json
import re
import subprocess
from datetime import datetime

DAYS = 14


def day_of(at):
    return datetime.fromtimestamp(at).strftime("%Y-%m-%d")


class Timeline:
    def __init__(self, store):
        self.store = store
        self.code = (None, [])  # The newest commit, and the lines made from it

    def days(self, before=None, days=DAYS):
        """Returns {"days": [{"day", "lines"}], "more": day or None}: the last days on which something happened."""
        found = {}
        with self.store.open() as db:
            for line in (*self.reviews(db), *self.notes(db), *self.sessions(db), *self.commits()):
                day = day_of(line["at"])
                if before is None or day < before:
                    found.setdefault(day, []).append(line)
        chosen = sorted(found, reverse=True)
        shown = [{"day": day, "lines": sorted(found[day], key=lambda line: line["at"], reverse=True)} for day in chosen[:days]]
        return {"days": shown, "more": chosen[days - 1] if len(chosen) > days else None, **({} if before else self.reports())}

    def reports(self):
        """The newest reports of agents, and what was committed since then without one."""
        with self.store.open() as db:
            return {"reports": self.sessions(db, 2), "unreported": self.unreported(db)}

    def unreported(self, db):
        """{count, newest, at} of the commits after the last report, or None. Before the first report nothing is missing."""
        last = db.execute("SELECT MAX(at) FROM agent_notes").fetchone()[0]
        if last is None:
            return None
        commits = [line.split("\x1f", 1) for line in self.git("log", "--branches", "--no-merges", "--format=%ct%x1f%s", f"--since=@{int(last)}").splitlines()]
        commits = [(int(at), subject) for at, subject in commits if int(at) > last]
        return {"count": len(commits), "newest": max(commits)[1], "at": max(commits)[0]} if commits else None

    @staticmethod
    def reviews(db):
        """One line per topic and day, with the last verdict of each round."""
        places = {(row["area"], row["name"]): row for row in db.execute(
            "SELECT pieces.area, pieces.name, pieces.files, rounds.number, topics.id AS topic, topics.name AS title FROM pieces "
            "JOIN rounds ON rounds.id = pieces.round JOIN topics ON topics.id = rounds.topic")}
        lines = {}

        def line_for(area, name, at):
            place = places.get((area, name))
            if place is None:
                return None, None
            line = lines.setdefault((place["topic"], day_of(at)), {
                "kind": "review", "area": area, "topic": place["topic"], "title": place["title"], "at": at,
                "verdicts": {}, "comments": 0, "marks": 0, "fixed": 0, "wrong": 0, "arrived": 0, "changed": 0})
            line["at"] = max(line["at"], at)
            return line, place["number"]

        marks = {row["entry"]: row["number"] for row in db.execute("SELECT entry, COUNT(*) AS number FROM marks WHERE entry IS NOT NULL GROUP BY entry")}
        for entry in db.execute("SELECT * FROM entries WHERE NOT undone AND at IS NOT NULL ORDER BY id"):
            touched = []
            for name in json.loads(entry["covers"]):
                line, number = line_for(entry["area"], name, entry["at"])
                if line is None:
                    continue
                if entry["rating"]:
                    line["verdicts"].setdefault(number, {})[name] = (entry["rating"], entry["version"], entry["own"], places[entry["area"], name]["files"] != "{}")
                line["marks"] += marks.pop(entry["id"], 0)  # All of them are on files of one round
                if entry["comment"] and line not in touched:
                    line["comments"] += 1
                    touched.append(line)
        for row in db.execute("SELECT mark_log.at, mark_log.kind, marks.area, marks.name FROM mark_log JOIN marks ON marks.id = mark_log.mark WHERE who = 'user' AND NOT undone"):
            line, _ = line_for(row["area"], row["name"], row["at"])
            if line:
                line[row["kind"]] += 1
        for event in db.execute("SELECT * FROM events WHERE kind IN ('arrived', 'changed')"):
            line, _ = line_for(event["area"], event["name"], event["at"])
            if line:
                line[event["kind"]] += 1
        for line in lines.values():
            line["verdicts"] = [Timeline.sum_up(number, said) for number, said in sorted(line["verdicts"].items(), reverse=True)]
        return list(lines.values())

    @staticmethod
    def sum_up(number, said):
        """{name: (rating, version, own, still there)} of one round -> its verdict, and how many files got another one."""
        # Files that only the game uses now, or that are gone, had older verdicts under the same name
        values = [value for value in said.values() if value[3]] or list(said.values())
        whole = [value[:2] for value in values if not value[2]] or [value[:2] for value in values]
        common = max(whole, key=whole.count)
        return {"round": number, "rating": common[0], "version": common[1], "others": sum(value[:2] != common for value in values)}

    @staticmethod
    def notes(db):
        """What happened to tasks, questions and milestones: the last step of each day. New ideas are one line per day."""
        lines, ideas = {}, {}
        # Closed by an agent with his words: he sees them, and can open it again
        words = {row["line"]: row["words"] for row in db.execute("SELECT line, words FROM closings WHERE words IS NOT NULL AND reopened IS NULL")}
        for row in db.execute("SELECT * FROM note_log WHERE NOT undone AND who != 'import' ORDER BY id"):
            before, after = json.loads(row["before"] or "null"), json.loads(row["after"])
            key, day = (row["note"], day_of(row["at"])), day_of(row["at"])
            new = before is None
            if after["kind"] == "idea":
                if new:
                    idea = ideas.setdefault(day, {"kind": "idea", "at": row["at"], "ideas": []})
                    idea["ideas"].append({"note": row["note"], "title": after["title"], "who": row["who"]})
                    idea["at"] = row["at"]
                continue
            if new or before["kind"] != after["kind"] or before["state"] != after["state"]:
                added = new or before["kind"] != after["kind"] or key in lines and lines[key]["added"]
                lines[key] = {"kind": "note", "at": row["at"], "note": row["note"], "type": after["kind"], "title": after["title"],
                              "state": after["state"], "added": bool(added), "who": row["who"], "words": words.get(row["id"])}
        return [*lines.values(), *ideas.values()]

    def newest_session(self):
        """Changes with every session note, so an open page knows that there is something new."""
        with self.store.open() as db:
            return db.execute("SELECT MAX(id) FROM agent_notes").fetchone()[0]

    @staticmethod
    def sessions(db, newest=-1):
        return [{"kind": "session", "at": row["at"], "id": row["id"], "who": f"agent {row['role']}", "did": row["did"], "next": row["next"],
                 "problems": row["problems"], "test": row["test"], "phase": row["title"]}
                for row in db.execute("SELECT agent_notes.*, notes.title FROM agent_notes LEFT JOIN notes ON notes.id = agent_notes.phase "
                                      "ORDER BY agent_notes.id DESC LIMIT ?", (newest,))]

    def git(self, *arguments):
        try:
            result = subprocess.run(["git", "--git-dir", str(self.store.data / "code.git"), *arguments], capture_output=True, text=True)
        except FileNotFoundError:
            return ""  # The demo also works without git
        return result.stdout if result.returncode == 0 else ""

    def commits(self):
        """Merges into the main branch, and how many commits went there directly."""
        git, newest, main = self.git, None, None
        for branch in ("main", "master"):
            newest = newest or git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").strip() or None
            main = main or (branch if newest else None)
        if newest is None:
            return []
        known, lines = self.code
        if known != newest:
            lines, direct = [], {}
            for row in git("log", "--first-parent", "--format=%H%x1f%ct%x1f%P%x1f%s", f"refs/heads/{main}").splitlines():
                commit, at, parents, subject = row.split("\x1f", 3)
                at, parents = int(at), parents.split()
                if len(parents) > 1:
                    name = re.match(r"Merge (?:branch |pull request )?'?([^:' ]+)'?(?:: *(.+))?", subject)
                    text = (name[2] or name[1]) if name else subject
                    size = git("rev-list", "--count", f"{parents[0]}..{parents[1]}").strip()
                    lines.append({"kind": "code", "at": at, "commit": commit[:7], "title": text[:1].upper() + text[1:], "commits": int(size or 0)})
                else:
                    line = direct.setdefault(day_of(at), {"kind": "code", "at": at, "title": None, "commits": 0})
                    line["commits"] += 1
            lines += direct.values()
            self.code = (newest, lines)
        return [dict(line) for line in lines]
