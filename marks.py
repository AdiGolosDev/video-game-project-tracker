"""Marks: spots he draws on a picture, each with his own words.

A mark belongs to a file name and to exactly the version he saw (`version` is the fingerprint the page shows), never to
a newer one. Until he sends it with a verdict or a comment it is a draft, like typed text. Then it is open until he
says that it is fixed, whatever happens to the file, its round or the verdict. Agents only say what they did about it.
His browser also makes the pictures for the agents: it shows what he saw, and the server needs no image library.
"""

import base64
import binascii
import hashlib
import json
import re
import secrets
import time
import zlib

from review import Refused

MOST_MARKS = 30  # On one version of a picture
MOST_DRAFTS = 200
MOST_POINTS = 400
LONGEST_WORDS = 2000
LARGEST_PICTURE = 3_000_000  # Bytes
LARGEST_SIDE = 4096
VERDICTS = ("fixed", "wrong")
PICTURE_NAME = re.compile(r"[0-9a-f]{32}\.png")
KEY = re.compile(r"[0-9a-f]{32}")
VERSION = re.compile(r"[0-9a-f]{20}")
TABLES = """
CREATE TABLE IF NOT EXISTS marks (
    id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, -- Made in the browser, so sending it twice doesn't make two
    name TEXT NOT NULL, version TEXT NOT NULL, number INTEGER NOT NULL,
    file TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, -- The picture he drew on
    frame INTEGER NOT NULL, frames INTEGER NOT NULL, -- From 1. Both are 0 if it doesn't move
    points TEXT NOT NULL, words TEXT NOT NULL, at REAL NOT NULL,
    entry INTEGER, -- What he sent it with. Empty: a draft
    spot TEXT, -- The cut-out
    UNIQUE (name, version, number)
);
-- What happened to a mark after he sent it: an agent did something (fix), or he says it is fixed or still wrong
CREATE TABLE IF NOT EXISTS mark_log (
    id INTEGER PRIMARY KEY, mark INTEGER NOT NULL, at REAL NOT NULL, who TEXT NOT NULL, kind TEXT NOT NULL, words TEXT NOT NULL,
    name TEXT, version TEXT, frame INTEGER, -- The file it is about: named by the agent, or looked at by him
    undone INTEGER NOT NULL DEFAULT 0
);
-- The whole picture with all marks of this frame
CREATE TABLE IF NOT EXISTS mark_pictures (
    name TEXT NOT NULL, version TEXT NOT NULL, frame INTEGER NOT NULL, picture TEXT NOT NULL, PRIMARY KEY (name, version, frame)
);
"""
# content: what is in the picture he looked at. An older version must still be able to write these tables
NEW_COLUMNS = (("marks", "content TEXT"), ("mark_log", "content TEXT"))


def clean_png(data):
    """Returns the PNG with nothing but the picture in it, or refuses."""
    if len(data) > LARGEST_PICTURE:
        raise Refused("This picture is too big.")
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise Refused("Only PNG pictures work here.")
    clean, at, kinds = bytearray(data[:8]), 8, []
    while at + 12 <= len(data):
        size, kind = int.from_bytes(data[at:at + 4], "big"), data[at + 4:at + 8]
        end = at + 12 + size
        if end > len(data) or zlib.crc32(data[at + 4:end - 4]) != int.from_bytes(data[end - 4:end], "big"):
            break
        if not kinds:
            sides = [int.from_bytes(data[at + 8 + side:at + 12 + side], "big") for side in (0, 4)]
            if kind != b"IHDR" or size != 13 or not all(0 < side <= LARGEST_SIDE for side in sides):
                break
        kinds.append(kind)
        if kind in (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"):
            clean += data[at:end]
        if kind == b"IEND":
            if b"IDAT" in kinds:
                return bytes(clean)
            break
        at = end
    raise Refused("This picture is damaged.")


def without_round(name):
    """enemies/dragon_v7_idle and enemies/dragon_v8_idle are the same picture in two rounds."""
    folder, slash, base = name.rpartition("/")
    return folder + slash + re.sub(r"_v\d+(?=_|$)", "", base)


def whole_number(value, least, most):
    if type(value) is not int or not least <= value <= most:
        raise Refused("This mark can't be read.")
    return value


class Marks:
    def __init__(self, store):
        self.store = store
        self.folder = store.data / "marks"
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.contents = {}  # (file, signature) -> what is in it, so a file is only read once

    def content_of(self, item):
        """Tells pictures apart by what is in them: saved again, copied or with a new .aseprite beside it, it is still the same one."""
        path = next((path for path in item["_"]["paths"] if path.name == item["file"]), None)
        if path is None:
            return item["token"]
        key = (str(path), item["_"]["files"][path.name])
        if key not in self.contents:
            try:
                with path.open("rb") as file:
                    self.contents[key] = hashlib.file_digest(file, "sha256").hexdigest()
            except FileNotFoundError:  # Just being replaced by a sync
                return item["token"]
        return self.contents[key]

    def is_same(self, mark, item):
        """Is this the picture he drew on?"""
        if mark["version"] == item["token"]:
            return True
        return mark["content"] is not None and item["name"] == mark["name"] and self.content_of(item) == mark["content"]

    def for_page(self):
        """All drafts, and what he sent about the versions that are shown now."""
        shown = {}
        for _, _, item in self.items():
            shown.setdefault(item["name"], []).append(item)
        with self.store.open() as db:
            closed = {mark for mark, log in self.logs(db).items() if self.is_closed(log)}
            found = []
            for row in db.execute("SELECT * FROM marks ORDER BY number"):
                same = next((item for item in shown.get(row["name"], ()) if self.is_same(row, item)), None)
                if same or row["entry"] is None:  # The page knows a picture by the fingerprint of today
                    found.append(self.visible(row) | {"closed": row["id"] in closed, **({"version": same["token"]} if same else {})})
            return found

    @staticmethod
    def visible(row):
        return {**{key: row[key] for key in ("key", "name", "version", "number", "file", "width", "height", "frame", "frames", "words")},
                "points": json.loads(row["points"]), "sent": row["entry"] is not None, "pictured": row["spot"] is not None}

    # ---------- Drawing ----------

    def save(self, key, name, version, file, width, height, frame, frames, points, words, number):
        """Saves a new or a changed draft. Returns its number, which can be another one if two devices took the same."""
        if not (isinstance(key, str) and KEY.fullmatch(key) and isinstance(version, str) and VERSION.fullmatch(version)
                and isinstance(name, str) and isinstance(file, str) and 0 < len(file) <= 300 and "/" not in file):
            raise Refused("This mark can't be read.")
        if not isinstance(words, str) or len(words) > LONGEST_WORDS:
            raise Refused(f"At most {LONGEST_WORDS} characters fit to a mark.")
        for side in (width, height):
            whole_number(side, 1, 100_000)
        whole_number(frames, 0, 100_000)
        whole_number(frame, min(frames, 1), frames)
        whole_number(number, 1, 10_000)
        if not isinstance(points, list) or not 1 <= len(points) <= MOST_POINTS or any(not isinstance(point, list) or len(point) != 2 for point in points):
            raise Refused("This mark can't be read.")
        for x, y in points:
            whole_number(x, 0, width)
            whole_number(y, 0, height)
        seen = next((item for _, _, item in self.items() if item["name"] == name and item["token"] == version), None)
        content = self.content_of(seen) if seen else None
        with self.store.change(revision=False) as db:
            known = db.execute("SELECT * FROM marks WHERE key = ?", (key,)).fetchone()
            if known:
                if known["entry"] is not None:
                    raise Refused("This mark was sent already.")
                db.execute("UPDATE marks SET points = ?, words = ? WHERE id = ?", (json.dumps(points), words, known["id"]))
                return known["number"]
            if db.execute("SELECT 1 FROM pieces WHERE area = 'art' AND name = ?", (name,)).fetchone() is None:
                raise Refused("This picture is gone. Reload the page.")
            numbers = {row["number"] for row in db.execute("SELECT number FROM marks WHERE name = ? AND version = ?", (name, version))}
            drafts = db.execute("SELECT COUNT(*) FROM marks WHERE entry IS NULL").fetchone()[0]
            if len(numbers) >= MOST_MARKS or drafts >= MOST_DRAFTS:
                raise Refused(f"At most {MOST_MARKS} marks fit on a picture." if len(numbers) >= MOST_MARKS else "Send some of your marks first.")
            if number in numbers:
                number = max(numbers) + 1
            db.execute("INSERT INTO marks (key, name, version, number, file, width, height, frame, frames, points, words, at, content) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (key, name, version, number, file, width, height, frame, frames, json.dumps(points), words, time.time(), content))
            return number

    def remove(self, key):
        """Takes a draft away. What he sent stays."""
        with self.store.change(revision=False) as db:
            row = db.execute("SELECT * FROM marks WHERE key = ?", (key,)).fetchone()
            if row is None:
                return
            if row["entry"] is not None:
                raise Refused("This mark was sent already.")
            db.execute("DELETE FROM marks WHERE id = ?", (row["id"],))
            old = [row["spot"]]
            place = (row["name"], row["version"], row["frame"])
            if not db.execute("SELECT 1 FROM marks WHERE name = ? AND version = ? AND frame = ?", place).fetchone():
                old += [whole["picture"] for whole in db.execute("SELECT picture FROM mark_pictures WHERE name = ? AND version = ? AND frame = ?", place)]
                db.execute("DELETE FROM mark_pictures WHERE name = ? AND version = ? AND frame = ?", place)
        self.forget(old)

    def add_pictures(self, key, spot=None, whole=None):
        """The cut-out of a draft, and the whole picture of its frame."""
        try:
            pictures = [clean_png(base64.b64decode(picture, validate=True)) if picture else None for picture in (spot, whole)]
        except (TypeError, ValueError, binascii.Error):
            raise Refused("This picture is damaged.") from None
        names = []
        for picture in pictures:
            names.append(secrets.token_hex(16) if picture else None)
            if picture:
                (self.folder / f"{names[-1]}.png").write_bytes(picture)
        old = []
        try:
            with self.store.change(revision=False) as db:
                row = db.execute("SELECT * FROM marks WHERE key = ?", (key,)).fetchone()
                if row is None:
                    raise Refused("This mark is gone.")
                if names[0]:
                    if row["entry"] is not None:
                        raise Refused("This mark was sent already.")
                    db.execute("UPDATE marks SET spot = ? WHERE id = ?", (names[0], row["id"]))
                    old.append(row["spot"])
                if names[1]:
                    place = (row["name"], row["version"], row["frame"])
                    old += [whole["picture"] for whole in db.execute("SELECT picture FROM mark_pictures WHERE name = ? AND version = ? AND frame = ?", place)]
                    db.execute("INSERT OR REPLACE INTO mark_pictures VALUES (?, ?, ?, ?)", (*place, names[1]))
        except BaseException:
            self.forget(names)
            raise
        self.forget(old)

    def forget(self, names):
        for name in filter(None, names):
            (self.folder / f"{name}.png").unlink(missing_ok=True)

    # ---------- Sending, as a part of what he says ----------

    def drafts(self, keys, names):
        """Checks the marks that go along with what he says about these files. Returns the names they are on."""
        if not isinstance(keys, list) or len(keys) > MOST_DRAFTS or not all(isinstance(key, str) for key in keys):
            raise Refused("These marks can't be read.")
        with self.store.open() as db:
            rows = [db.execute("SELECT * FROM marks WHERE key = ? AND entry IS NULL", (key,)).fetchone() for key in keys]
        if not all(row and row["name"] in names for row in rows):
            raise Refused("A mark is gone or was sent already. Reload the page.")
        return list(dict.fromkeys(row["name"] for row in rows))

    def about(self, db, entry):
        """What he marked with one entry, for the history."""
        logs = self.logs(db)
        return [{key: row[key] for key in ("number", "name", "frame", "frames", "words")}
                | {"picture": row["spot"] and f"/mark/{row['spot']}.png", "log": logs.get(row["id"], [])}
                for row in db.execute("SELECT * FROM marks WHERE entry = ? ORDER BY name, number", (entry,))]

    # ---------- Is it fixed? ----------

    @staticmethod
    def logs(db):
        """{mark: [what happened, oldest first]}"""
        logs = {}
        for row in db.execute("SELECT * FROM mark_log WHERE NOT undone ORDER BY id"):
            logs.setdefault(row["mark"], []).append({key: row[key] for key in ("id", "at", "who", "kind", "words", "name", "version", "frame", "content")})
        return logs

    @staticmethod
    def is_closed(log):
        return any(line["kind"] == "fixed" for line in log)

    def get(self, db, number):
        row = db.execute("SELECT * FROM marks WHERE id = ? AND entry IS NOT NULL", (number,)).fetchone()
        if row is None:
            raise Refused(f"There is no mark {number}.")
        if self.is_closed(self.logs(db).get(row["id"], [])):
            raise Refused(f"The user says mark {number} is fixed already.")
        return row

    def judge(self, mark, verdict, words="", name=None, version=None, frame=None):
        """He says "fixed" or "still wrong", and which file he looked at. Returns the id of the line, for undo."""
        if verdict not in VERDICTS or not isinstance(words, str) or len(words) > LONGEST_WORDS:
            raise Refused("This can't be saved.")
        if not (name is None or isinstance(name, str)) or not (version is None or isinstance(version, str) and VERSION.fullmatch(version)):
            raise Refused("This can't be saved.")
        if frame is not None:
            whole_number(frame, 0, 100_000)
        seen = next((item for _, _, item in self.items() if item["name"] == name and item["token"] == version), None)
        content = self.content_of(seen) if seen else None
        with self.store.change(revision=False) as db:
            self.get(db, whole_number(mark, 1, 2**53))
            return db.execute("INSERT INTO mark_log (mark, at, who, kind, words, name, version, frame, content) VALUES (?, ?, 'user', ?, ?, ?, ?, ?, ?)",
                              (mark, time.time(), verdict, words.strip(), name, version, frame, content)).lastrowid

    def undo(self, number):
        with self.store.change(revision=False) as db:
            line = db.execute("SELECT * FROM mark_log WHERE id = ? AND who = 'user' AND NOT undone", (number,)).fetchone()
            if line is None or db.execute("SELECT 1 FROM mark_log WHERE mark = ? AND id > ? AND NOT undone", (line["mark"], number)).fetchone():
                raise Refused("This can't be undone any more.")
            db.execute("UPDATE mark_log SET undone = 1 WHERE id = ?", (number,))

    def fix(self, mark, who, words, name=None, frame=None):
        """An agent says what it did, and which file and frame shows it. That closes nothing. Returns True if the file is there."""
        with self.store.change(revision=False) as db:
            self.get(db, mark)
            db.execute("INSERT INTO mark_log (mark, at, who, kind, words, name, frame) VALUES (?, ?, ?, 'fix', ?, ?, ?)", (mark, time.time(), who, words, name, frame))
        return name is None or any(item["name"] == name for _, _, item in self.items())

    def items(self):
        """Every picture that is there now: (topic, round, item)."""
        return [(topic, part, item) for topic in self.store.review.lists()["art"] for part in topic["rounds"] for item in part["pieces"]]

    def answer_of(self, mark, log, items, topics):
        """What he can compare the mark with: {item, frame, same, missing}, or None if there is nothing new.
        same: the same place can be shown. Otherwise only the whole picture is honest."""
        judged = [line for line in log if line["kind"] == "wrong"]
        since = judged[-1]["id"] if judged else 0

        def is_new(item):
            return not self.is_same(mark, item) and not any(
                line["version"] == item["token"] or line["content"] and line["content"] == self.content_of(item) for line in judged)

        said = next((line for line in reversed(log) if line["kind"] == "fix" and line["id"] > since), None)
        found, frame = None, None
        if said and said["name"]:
            named = [item for _, _, item in items if item["name"] == said["name"]]
            if not named:
                return {"item": None, "frame": None, "same": False, "missing": said["name"]}
            # The newest one, if the game has an older copy
            found, frame = max(named, key=lambda item: item["changed"]), said["frame"]
        else:
            there = [item for _, _, item in items if item["name"] == mark["name"]]
            if there and all(is_new(item) for item in there):
                found = max(there, key=lambda item: item["changed"])  # The same file, reworked
            elif newer := next((part for topic, part, _ in items if topic["id"] == topics.get(mark["name"], {}).get("topic")
                                and part["number"] > topics[mark["name"]]["number"]), None):
                pieces = [item for item in newer["pieces"] if is_new(item)]
                found = next((item for item in pieces if without_round(item["name"]) == without_round(mark["name"])), None) \
                    or next((item for item in pieces if item["name"] == newer["main"]), None)
        if found is None:
            return {"item": None, "frame": None, "same": False, "missing": None} if said else None
        return {"item": found, "frame": frame, "same": without_round(found["name"]) == without_round(mark["name"]), "missing": None}

    def overview(self, names=None):
        """Everything he sent, newest first: the mark, its topic, its pictures, its log, and what it can be compared with."""
        items = self.items()
        with self.store.open() as db:
            topics = {row["name"]: dict(row) for row in db.execute(
                "SELECT pieces.name, rounds.number, topics.id AS topic, topics.name AS title FROM pieces JOIN rounds ON rounds.id = pieces.round "
                "JOIN topics ON topics.id = rounds.topic WHERE pieces.area = 'art'")}
            wholes = {(row["name"], row["version"], row["frame"]): row["picture"] for row in db.execute("SELECT * FROM mark_pictures")}
            logs = self.logs(db)
            rows = db.execute("SELECT marks.*, entries.at AS said FROM marks JOIN entries ON entries.id = marks.entry ORDER BY marks.entry DESC, marks.name, marks.number").fetchall()
        result = []
        for row in rows:
            if names is not None and row["name"] not in names:
                continue
            place, log = topics.get(row["name"], {"topic": None, "title": row["name"], "number": 0}), logs.get(row["id"], [])
            closed = self.is_closed(log)
            result.append({**dict(row), "points": json.loads(row["points"]), "whole": wholes.get((row["name"], row["version"], row["frame"])),
                           "round": place["number"], "topic": place["topic"], "title": place["title"], "log": log, "open": not closed,
                           "current": any(item["name"] == row["name"] and self.is_same(row, item) for _, _, item in items),
                           "answer": None if closed else self.answer_of(row, log, items, topics)})
        return result

    def open_for_page(self):
        """The open marks with what the page needs to compare them."""
        shown = []
        for mark in self.overview():
            if not mark["open"]:
                continue
            answer = mark["answer"]
            item = answer and answer["item"]
            sides = [[point[side] for point in mark["points"]] for side in (0, 1)]
            shown.append({**{key: mark[key] for key in ("id", "number", "name", "topic", "round", "frame", "frames", "width", "height", "words", "said", "log", "current")},
                          "box": [min(sides[0]), min(sides[1]), max(sides[0]), max(sides[1])], "picture": mark["spot"] and f"/mark/{mark['spot']}.png",
                          "answer": answer and {"frame": answer["frame"], "same": answer["same"], "missing": answer["missing"],
                                                "item": item and {key: item[key] for key in ("name", "folder", "token", "preview")}}})
        return shown

    # ---------- For the agents ----------

    def sent_pictures(self):
        """The names of the pictures of all marks he sent."""
        with self.store.open() as db:
            return {row[0] for row in db.execute(
                "SELECT spot FROM marks WHERE entry IS NOT NULL AND spot IS NOT NULL UNION SELECT picture FROM mark_pictures JOIN marks USING (name, version, frame) "
                "WHERE entry IS NOT NULL")}

    def pictures(self, names):
        """{name: picture as text} of marks he sent."""
        known, found = self.sent_pictures(), {}
        for name in names:
            file = self.folder / f"{name}.png"
            if name in known and file.exists():
                found[name] = base64.b64encode(file.read_bytes()).decode()
        return found
