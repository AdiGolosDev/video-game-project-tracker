"""Marks: spots he draws on a picture, parts of a song or moments in a film, each with his own words.

A mark belongs to a file name and to exactly the version he saw (`version` is the fingerprint the page shows), never to
a newer one. Until he sends it with a verdict or a comment it is a draft, like typed text. Then it is open until he
says that it is fixed, whatever happens to the file, its round or the verdict. Agents only say what they did about it.
His browser also makes the pictures for the agents: it shows what he saw, and the server needs no image library.

A part of a song is kept like a spot on a very flat picture: its width is the length of the song in milliseconds, and
the two points are where the part begins and ends. `frame` in the log is then also a time in milliseconds.

A moment in a film with SFX is kept the same way. `file` says which version of the sound he watched, and `frame` is the
picture that was on his screen. Each version is a film of its own, so an agent names one like "jump_v2/B.mp4".
"""

import base64
import binascii
import hashlib
import json
import re
import secrets
import struct
import time
import zlib

from game_tracker import hearing
from game_tracker import library
from game_tracker.closing import Closing
from game_tracker.review import Refused

MOST_MARKS = 30  # On one version of a picture
MOST_DRAFTS = 200
MOST_POINTS = 400
LONGEST_WORDS = 2000
LARGEST_PICTURE = 3_000_000  # Bytes
LARGEST_SIDE = 4096
LARGEST_SOUND = 6_000_000
LONGEST_PART = 30_000  # Milliseconds
LONGEST_SONG = 3_600_000
TIMED = {"music": 100, "effects": 1}  # Marked by time: the shortest part in milliseconds. For a film, one picture is enough
VERDICTS = ("fixed", "wrong")
PICTURE_NAME = re.compile(r"[0-9a-f]{32}\.(png|wav)")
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
# content: what is in the file he looked at. sound: the part of a song as he heard it.
# An older version must still be able to read and write these tables
NEW_COLUMNS = (("marks", "content TEXT"), ("mark_log", "content TEXT"), ("marks", "area TEXT NOT NULL DEFAULT 'art'"), ("marks", "sound TEXT"))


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


def clean_wav(data):
    """Returns the sound with nothing but the sound in it, or refuses."""
    if len(data) > LARGEST_SOUND:
        raise Refused("This sound is too big.")
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise Refused("Only WAV sounds work here.")
    at, kind = 12, None
    while at + 8 <= len(data):
        name, size = data[at:at + 4], int.from_bytes(data[at + 4:at + 8], "little")
        content = data[at + 8:at + 8 + size]
        if len(content) < size:
            break
        if name == b"fmt ":
            kind = content[:16]
            form, channels, rate, _, frame, bits = struct.unpack("<HHIIHH", kind) if len(kind) == 16 else (0,) * 6
            if form != 1 or channels not in (1, 2) or not 8000 <= rate <= 48000 or bits != 16 or frame != channels * 2:
                break
            kind = struct.pack("<HHIIHH", 1, channels, rate, rate * frame, frame, 16)
        elif name == b"data" and kind and size:
            content = content[:size - size % struct.unpack("<H", kind[12:14])[0]]
            return b"RIFF" + struct.pack("<I", 36 + len(content)) + b"WAVEfmt " + struct.pack("<I", 16) + kind + b"data" + struct.pack("<I", len(content)) + content
        at += 8 + size + size % 2
    raise Refused("This sound is damaged.")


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
        path = next((path for path in item["_"]["paths"] if path.name == item.get("file")), None)  # None for films: all versions count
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
        for topic, _, item in self.items():
            shown.setdefault((topic["area"], item["name"]), []).append(item)
        with self.store.open() as db:
            closed = {mark for mark, log in self.logs(db).items() if self.is_closed(log)}
            found = []
            for row in db.execute("SELECT * FROM marks ORDER BY number"):
                same = next((item for item in shown.get((row["area"], row["name"]), ()) if self.is_same(row, item)), None)
                if same or row["entry"] is None:  # The page knows a picture by the fingerprint of today
                    found.append(self.visible(row) | {"closed": row["id"] in closed, **({"version": same["token"]} if same else {})})
            return found

    @staticmethod
    def visible(row):
        return {**{key: row[key] for key in ("key", "area", "name", "version", "number", "file", "width", "height", "frame", "frames", "words")},
                "points": json.loads(row["points"]), "sent": row["entry"] is not None, "pictured": row["spot"] is not None}

    # ---------- Drawing ----------

    def save(self, key, name, version, file, width, height, frame, frames, points, words, number, area="art"):
        """Saves a new or a changed draft. Returns its number, which can be another one if two devices took the same."""
        if not (isinstance(key, str) and KEY.fullmatch(key) and isinstance(version, str) and VERSION.fullmatch(version)
                and isinstance(name, str) and isinstance(file, str) and 0 < len(file) <= 300 and "/" not in file):
            raise Refused("This mark can't be read.")
        if not isinstance(words, str) or len(words) > LONGEST_WORDS:
            raise Refused(f"At most {LONGEST_WORDS} characters fit to a mark.")
        if area not in library.FIND:
            raise Refused("This mark can't be read.")
        whole_number(width, 1, LONGEST_SONG if area in TIMED else 100_000)
        whole_number(height, 1, 100_000)
        whole_number(frames, 0, 100_000)
        whole_number(frame, min(frames, 1), frames)
        whole_number(number, 1, 10_000)
        if not isinstance(points, list) or not 1 <= len(points) <= MOST_POINTS or any(not isinstance(point, list) or len(point) != 2 for point in points):
            raise Refused("This mark can't be read.")
        for x, y in points:
            whole_number(x, 0, width)
            whole_number(y, 0, height)
        if area in TIMED and (len(points) != 2 or not TIMED[area] <= points[1][0] - points[0][0] <= LONGEST_PART):
            raise Refused(f"A part can be {LONGEST_PART // 1000} seconds long.")
        seen = self.find_item(area, name, version)
        if area == "effects" and (not frames or seen and file not in seen["files"]):
            raise Refused("This mark can't be read.")
        content = self.content_of(seen) if seen else None
        old = []
        try:
            return self.save_in(key, name, version, file, width, height, frame, frames, points, words, number, area, content, old)
        finally:
            self.forget(old)

    def save_in(self, key, name, version, file, width, height, frame, frames, points, words, number, area, content, old):
        with self.store.change(revision=False) as db:
            known = db.execute("SELECT * FROM marks WHERE key = ?", (key,)).fetchone()
            if known:
                if known["entry"] is not None:
                    raise Refused("This mark was sent already.")
                if json.loads(known["points"]) != points:  # What was cut out before shows another place
                    db.execute("UPDATE marks SET spot = NULL, sound = NULL WHERE id = ?", (known["id"],))
                    old += [known["spot"], known["sound"]]
                db.execute("UPDATE marks SET points = ?, frame = ?, words = ? WHERE id = ?", (json.dumps(points), frame, words, known["id"]))
                return known["number"]
            if db.execute("SELECT 1 FROM pieces WHERE area = ? AND name = ?", (area, name)).fetchone() is None:
                raise Refused("This file is gone. Reload the page.")
            numbers = {row["number"] for row in db.execute("SELECT number FROM marks WHERE name = ? AND version = ?", (name, version))}
            drafts = db.execute("SELECT COUNT(*) FROM marks WHERE entry IS NULL").fetchone()[0]
            if len(numbers) >= MOST_MARKS or drafts >= MOST_DRAFTS:
                raise Refused(f"At most {MOST_MARKS} marks fit on one file." if len(numbers) >= MOST_MARKS else "Send some of your marks first.")
            if number in numbers:
                number = max(numbers) + 1
            db.execute("INSERT INTO marks (key, name, version, number, file, width, height, frame, frames, points, words, at, content, area) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (key, name, version, number, file, width, height, frame, frames, json.dumps(points), words, time.time(), content, area))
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
            old = [row["spot"], row["sound"]]
            place = (row["name"], row["version"], row["frame"])
            if not db.execute("SELECT 1 FROM marks WHERE name = ? AND version = ? AND frame = ?", place).fetchone():
                old += [whole["picture"] for whole in db.execute("SELECT picture FROM mark_pictures WHERE name = ? AND version = ? AND frame = ?", place)]
                db.execute("DELETE FROM mark_pictures WHERE name = ? AND version = ? AND frame = ?", place)
        self.forget(old)

    def add_pictures(self, key, spot=None, whole=None, sound=None):
        """The cut-out of a draft and the whole picture of its frame, or the waveform and the sound of a part."""
        try:
            pictures = [clean(base64.b64decode(content, validate=True)) if content else None for content, clean in ((spot, clean_png), (whole, clean_png), (sound, clean_wav))]
        except (TypeError, ValueError, binascii.Error):
            raise Refused("This picture is damaged.") from None
        names = []
        for picture in pictures:
            names.append(secrets.token_hex(16) if picture else None)
            if picture:
                (self.folder / f"{names[-1]}.{'wav' if len(names) == 3 else 'png'}").write_bytes(picture)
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
                if names[2]:
                    if row["entry"] is not None or row["area"] not in TIMED:
                        raise Refused("This mark can't get a sound.")
                    db.execute("UPDATE marks SET sound = ? WHERE id = ?", (names[2], row["id"]))
                    old.append(row["sound"])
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
            for kind in ("png", "wav"):
                (self.folder / f"{name}.{kind}").unlink(missing_ok=True)

    # ---------- Sending, as a part of what he says ----------

    def drafts(self, keys, area, names):
        """Checks the marks that go along with what he says about these files. Returns the names they are on."""
        if not isinstance(keys, list) or len(keys) > MOST_DRAFTS or not all(isinstance(key, str) for key in keys):
            raise Refused("These marks can't be read.")
        with self.store.open() as db:
            rows = [db.execute("SELECT * FROM marks WHERE key = ? AND entry IS NULL", (key,)).fetchone() for key in keys]
        if not all(row and row["area"] == area and row["name"] in names for row in rows):
            raise Refused("A mark is gone or was sent already. Reload the page.")
        return list(dict.fromkeys(row["name"] for row in rows))

    def about(self, db, entry):
        """What he marked with one entry, for the history."""
        logs = self.logs(db)
        return [{key: row[key] for key in ("number", "area", "name", "file", "frame", "frames", "words")} | {"points": json.loads(row["points"]) if row["area"] in TIMED else None}
                | {"sound": row["sound"] and f"/mark/{row['sound']}.wav", "picture": row["spot"] and f"/mark/{row['spot']}.png", "log": logs.get(row["id"], [])}
                for row in db.execute("SELECT * FROM marks WHERE entry = ? ORDER BY name, number", (entry,))]

    # ---------- Is it fixed? ----------

    @staticmethod
    def logs(db):
        """{mark: [what happened, oldest first]}"""
        logs = {}
        for row in db.execute("SELECT * FROM mark_log WHERE NOT undone ORDER BY id"):
            logs.setdefault(row["mark"], []).append({key: row[key] for key in ("id", "at", "who", "kind", "words", "name", "version", "frame", "content")})
        for mark, line in Closing.closed_marks(db).items():
            if not Marks.is_closed(logs.setdefault(mark, [])):
                logs[mark].append(line)
        return logs

    @staticmethod
    def is_closed(log):
        return any(line["kind"] in ("fixed", "closed") for line in log)

    def get(self, db, number):
        row = db.execute("SELECT * FROM marks WHERE id = ? AND entry IS NOT NULL", (number,)).fetchone()
        if row is None:
            raise Refused(f"There is no mark {number}.")
        log = self.logs(db).get(row["id"], [])
        if self.is_closed(log):
            raise Refused(f"Mark {number} is closed already, {log[-1]['words']}." if log[-1]["kind"] == "closed" else f"The user says mark {number} is fixed already.")
        return row

    def judge(self, mark, verdict, words="", name=None, version=None, frame=None):
        """He says "fixed" or "still wrong", and which file he looked at. Returns the id of the line, for undo."""
        if verdict not in VERDICTS or not isinstance(words, str) or len(words) > LONGEST_WORDS:
            raise Refused("This can't be saved.")
        if not (name is None or isinstance(name, str)) or not (version is None or isinstance(version, str) and VERSION.fullmatch(version)):
            raise Refused("This can't be saved.")
        if frame is not None:
            whole_number(frame, 0, LONGEST_SONG)
        with self.store.open() as db:
            area = self.get(db, whole_number(mark, 1, 2**53))["area"]
        seen = self.find_item(area, name, version)
        content = self.content_of(seen) if seen else None
        with self.store.change(revision=False) as db:
            self.get(db, mark)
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
            area = self.get(db, mark)["area"]
            db.execute("INSERT INTO mark_log (mark, at, who, kind, words, name, frame) VALUES (?, ?, ?, 'fix', ?, ?, ?)", (mark, time.time(), who, words, name, frame))
        if area == "effects":
            return name is None or self.find_film(name, self.items()) is not None
        return name is None or any(topic["area"] == area and item["name"] == name for topic, _, item in self.items())

    # ---------- Films ----------

    @staticmethod
    def find_film(name, items):
        """(item, version) for a name like "jump_v2/B.mp4", or None."""
        folder, _, file = name.rpartition("/")
        return next(((item, version) for topic, _, item in items if topic["area"] == "effects" and item["name"] == folder
                     for version in item["versions"] if f"{version['name']}{library.FILM_TYPE}" == file), None)

    def newer_films(self, mark, topic, items):
        """The newest round of his topic, if he hasn't marked this very one."""
        pieces = [(part["number"], item) for of, part, item in items if of["area"] == "effects" and of["id"] == topic]
        newest = max(pieces, key=lambda piece: piece[0])[1] if pieces else None
        return newest if newest and not self.is_same(mark, newest) else None

    def name_film(self, number, text):
        """What an agent typed after --file, as the whole name of one film. He must never have to guess which one is meant."""
        mark, items = next((mark for mark in self.overview() if mark["id"] == number), None), self.items()
        newest = mark and self.newer_films(mark, mark["topic"], items)
        names = lambda item: " or ".join(f"{item['name']}/{version['name']}" for version in item["versions"])
        if text is None:
            if newest and len(newest["versions"]) > 1:
                raise Refused(f"Say which film shows it: --file {names(newest)}")
            return newest and f"{newest['name']}/{newest['versions'][0]['name']}{library.FILM_TYPE}"
        *_, folder, film = ["", *text.split("/")]
        if not folder and newest is None:
            raise Refused("There is no newer round of it yet. Name the film with its folder, such as --file jump_v2/B")
        item = next((item for topic, _, item in items if topic["area"] == "effects" and item["name"] == folder), None) if folder else newest
        if item is None:
            return f"{folder}/{film}{library.FILM_TYPE}"  # It comes with the next sync
        version = next((version["name"] for version in item["versions"] if version["name"].casefold() == film.casefold()), None)
        if version is None:
            raise Refused(f"There is no film {film[:60]!r} in {item['name']}. Say which one shows it: --file {names(item)}")
        return f"{item['name']}/{version}{library.FILM_TYPE}"

    def film_answer(self, mark, said, topic, items):
        """Which film he can compare his moment with. Only one an agent named, or the only one of a newer round."""
        name = said and said["name"]
        newest = self.newer_films(mark, topic, items)
        if not name and newest and len(newest["versions"]) == 1:
            name = f"{newest['name']}/{newest['versions'][0]['name']}{library.FILM_TYPE}"
        if not name:
            return {"item": None, "frame": None, "same": False, "missing": None} if said else None
        found = self.find_film(name, items)
        if found is None:
            return {"item": None, "frame": None, "same": False, "missing": name}
        item, version = found
        return {"item": item, "frame": said and said["frame"], "same": True, "missing": None, "film": {"name": name, "address": version["address"]}}

    def nearest_sound(self, mark):
        """Measures where the nearest sound starts, in milliseconds from his mark. See hearing.nearest."""
        start = mark["points"][0][0]
        try:
            levels = hearing.loudness((self.folder / f"{mark['sound']}.wav").read_bytes())
        except FileNotFoundError:
            return None
        before = min(start, hearing.NEAR)  # So much of the cut-out is in front of the mark
        return hearing.nearest(levels[:before + hearing.NEAR], before)

    def items(self):
        """Every picture, song and round of films that is there now: (topic, round, item)."""
        lists = self.store.review.lists()
        return [(topic, part, item) for area in library.FIND for topic in lists[area] for part in topic["rounds"] for item in part["pieces"]]

    def find_item(self, area, name, version):
        return next((item for topic, _, item in self.items() if topic["area"] == area and item["name"] == name and item["token"] == version), None)

    def answer_of(self, mark, log, items, topics):
        """What he can compare the mark with: {item, frame, same, missing}, or None if there is nothing new.
        same: the same place can be shown. Otherwise only the whole picture is honest."""
        judged = [line for line in log if line["kind"] == "wrong"]
        since = judged[-1]["id"] if judged else 0

        def is_new(item):
            return not self.is_same(mark, item) and not any(
                line["version"] == item["token"] or line["content"] and line["content"] == self.content_of(item) for line in judged)

        items, place = [(topic, part, item) for topic, part, item in items if topic["area"] == mark["area"]], topics.get((mark["area"], mark["name"]))
        said = next((line for line in reversed(log) if line["kind"] == "fix" and line["id"] > since), None)
        if mark["area"] == "effects":
            return self.film_answer(mark, said, place and place["topic"], items)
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
            elif newer := next((part for topic, part, _ in items if place and topic["id"] == place["topic"] and part["number"] > place["number"]), None):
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
            topics = {(row["area"], row["name"]): dict(row) for row in db.execute(
                "SELECT pieces.area, pieces.name, rounds.number, topics.id AS topic, topics.name AS title FROM pieces JOIN rounds ON rounds.id = pieces.round "
                "JOIN topics ON topics.id = rounds.topic")}
            wholes = {(row["name"], row["version"], row["frame"]): row["picture"] for row in db.execute("SELECT * FROM mark_pictures")}
            logs = self.logs(db)
            rows = db.execute("SELECT marks.*, entries.at AS said FROM marks JOIN entries ON entries.id = marks.entry ORDER BY marks.entry DESC, marks.name, marks.number").fetchall()
        result = []
        for row in rows:
            if names is not None and row["name"] not in names:
                continue
            place, log = topics.get((row["area"], row["name"]), {"topic": None, "title": row["name"], "number": 0}), logs.get(row["id"], [])
            closed = self.is_closed(log)
            result.append({**dict(row), "points": json.loads(row["points"]), "whole": wholes.get((row["name"], row["version"], row["frame"])),
                           "round": place["number"], "topic": place["topic"], "title": place["title"], "log": log, "open": not closed,
                           "current": any(topic["area"] == row["area"] and item["name"] == row["name"] and self.is_same(row, item) for topic, _, item in items),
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
            shown.append({**{key: mark[key] for key in ("id", "number", "area", "name", "file", "topic", "round", "frame", "frames", "width", "height", "words", "said", "log", "current")},
                          "box": [min(sides[0]), min(sides[1]), max(sides[0]), max(sides[1])], "picture": mark["spot"] and f"/mark/{mark['spot']}.png", "sound": mark["sound"] and f"/mark/{mark['sound']}.wav",
                          "answer": answer and {"frame": answer["frame"], "same": answer["same"], "missing": answer["missing"], **({"film": answer["film"]} if "film" in answer else {}),
                                                "item": item and {key: item.get(key) for key in ("name", "folder", "token", "preview", "small", "wave")}}})
        return shown

    # ---------- For the agents ----------

    def sent_pictures(self):
        """The names of the pictures and sounds of all marks he sent."""
        with self.store.open() as db:
            return {row[0] for row in db.execute(
                "SELECT spot FROM marks WHERE entry IS NOT NULL AND spot IS NOT NULL UNION SELECT picture FROM mark_pictures JOIN marks USING (name, version, frame) "
                "WHERE entry IS NOT NULL UNION SELECT sound FROM marks WHERE entry IS NOT NULL AND sound IS NOT NULL")}

    def pictures(self, names):
        """{name: picture as text} of marks he sent."""
        known, found = self.sent_pictures(), {}
        for name in names:
            file = next((file for kind in ("png", "wav") if name in known and (file := self.folder / f"{name}.{kind}").exists()), None)
            if file:
                found[name] = base64.b64encode(file.read_bytes()).decode()
        return found
