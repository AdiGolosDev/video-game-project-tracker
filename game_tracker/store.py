"""The database on the server. review.py holds what the user says, this file the rest: sync, login, backups."""

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time

from game_tracker import agents
from game_tracker import closing
from game_tracker import library
from game_tracker import marks
from game_tracker import notes
from game_tracker import review
from game_tracker import timeline
from game_tracker.review import Refused

SESSION_DAYS = 90
KEPT_BACKUPS = 30
FEEDBACK_FIELDS = ("comment", "rating", "rated_at", "version")

TABLES = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feedback (
    area TEXT NOT NULL, name TEXT NOT NULL,
    comment TEXT, rating TEXT, rated_at REAL, version TEXT,
    seen TEXT, -- The exact files the user saw: {"dragon.png": "size-time"}
    PRIMARY KEY (area, name)
);
-- What a rating wants the computer with the game to do. Kept until that computer reports back.
CREATE TABLE IF NOT EXISTS moves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE, target TEXT NOT NULL, seen TEXT NOT NULL, problem TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL,
    area TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, expires REAL NOT NULL);
"""


def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26).hex()


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, data):
        self.data = data
        self.files = data / "files"
        self.small = data / "small"
        self.backups = data / "backups"
        for folder in (data, self.files, self.small, self.backups):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.call = None  # The key of the agent's command that runs right now
        self.review = review.Review(self)
        self.notes = notes.Notes(self)
        self.marks = marks.Marks(self)
        self.closing = closing.Closing(self)
        self.timeline = timeline.Timeline(self)
        with self.open() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(TABLES + review.TABLES + notes.TABLES + marks.TABLES + agents.TABLES + closing.TABLES)
            db.execute("BEGIN IMMEDIATE")
            for table, column in (*agents.NEW_COLUMNS, *marks.NEW_COLUMNS):  # Since the first version
                if column.split()[0] not in [row["name"] for row in db.execute(f"PRAGMA table_info({table})")]:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
            self.closing.catch_up(db)
            db.execute("COMMIT")
            db.execute("BEGIN")
            old = any(True for _ in self.review.not_adopted(db))
            db.execute("COMMIT")
        if old:
            # Ratings from a version without rounds. Every file is its own topic then, so nothing looks different.
            with self.change() as db:
                self.review.settle(db, group=False)
                self.review.adopt(db)

    @contextlib.contextmanager
    def open(self):
        db = sqlite3.connect(self.data / "tracker.db", timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def change(self, keep=True, revision=True):
        """One transaction: everything in it is saved, or nothing. keep=False only tries it out.
        revision=False: nothing in the review lists changed, so they don't have to be made again."""
        with self.lock, self.open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                if self.call:
                    # In the same transaction as the change: if only the answer gets lost, a retry changes nothing
                    db.execute("INSERT OR IGNORE INTO agent_calls VALUES (?, ?, ?)", (self.call, time.time(), "This was done before."))
                if revision:
                    self.changed(db)
                db.execute("COMMIT" if keep else "ROLLBACK")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def changed(self, db):
        """Something in the review lists changed, so they have to be made again."""
        self.set_meta(db, "revision", secrets.token_hex(8))

    @staticmethod
    def get_meta(db, key, default=None):
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    @staticmethod
    def set_meta(db, key, value):
        db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value)))

    # ---------- What the page shows besides the lists ----------

    def status(self):
        with self.open() as db:
            return {"last_sync": self.get_meta(db, "last_sync"), "sync_problem": self.get_meta(db, "sync_problem")}

    @staticmethod
    def log(db, kind, area, name, data):
        db.execute("INSERT INTO events (at, kind, area, name, data) VALUES (?, ?, ?, ?, ?)",
                   (time.time(), kind, area, name, json.dumps(data, ensure_ascii=False)))

    # ---------- The sync ----------

    def import_feedback(self, areas):
        """Takes over the ratings of the old viewer. Only works once."""
        with self.change() as db:
            if self.get_meta(db, "imported") or db.execute("SELECT 1 FROM feedback").fetchone():
                raise Refused("The tracker already has ratings.")
            for area, entries in areas.items():
                for name, entry in entries.items():
                    unknown = set(entry) - {*FEEDBACK_FIELDS, "earlier", "commented_at"}
                    if area not in library.FIND or unknown:
                        raise Refused(f"Can't import {area}/{name}: unknown {', '.join(unknown) or 'area'}")
                    db.execute("INSERT INTO feedback (area, name, comment, rating, rated_at, version) VALUES (?, ?, ?, ?, ?, ?)",
                               (area, name, *(entry.get(field) for field in FEEDBACK_FIELDS)))
                    self.review.import_earlier(db, area, name, entry)
            self.review.adopt(db)
            self.set_meta(db, "imported", time.time())

    def for_sync(self):
        with self.open() as db:
            db.execute("BEGIN")  # Ratings and moves from the same moment
            feedback = {area: {} for area in library.FIND}
            for row in db.execute("SELECT * FROM feedback"):
                entry = {field: row[field] for field in FEEDBACK_FIELDS if row[field] is not None}
                feedback[row["area"]][row["name"]] = {
                    "entry": entry, "seen": json.loads(row["seen"]) if row["seen"] else None}
            self.review.add_earlier(db, feedback)
            moves = [{"id": row["id"], "name": row["name"], "target": row["target"], "seen": json.loads(row["seen"])}
                     for row in db.execute("SELECT * FROM moves ORDER BY id")]
            return {"imported": bool(self.get_meta(db, "imported")), "feedback": feedback, "moves": moves}

    def finish_sync(self, moves):
        """moves: [{id, problem, keep}]. A newer rating has a new id, so it is never dropped here."""
        with self.change() as db:
            for move in moves:
                row = db.execute("SELECT * FROM moves WHERE id = ?", (move["id"],)).fetchone()
                if row is None:
                    continue
                if move["problem"] and move["problem"] != row["problem"]:
                    self.log(db, "not moved", "art", row["name"], {"problem": move["problem"]})
                if move["keep"]:
                    db.execute("UPDATE moves SET problem = ? WHERE id = ?", (move["problem"], row["id"]))
                else:
                    db.execute("DELETE FROM moves WHERE id = ?", (row["id"],))
            self.review.settle(db)
            self.set_meta(db, "last_sync", time.time())
            self.set_meta(db, "sync_problem", None)

    def sync_problem(self, text):
        with self.change() as db:
            self.set_meta(db, "sync_problem", text)

    # ---------- Login ----------

    def set_password(self, password):
        if len(password) < 10:
            raise Refused("Please use at least 10 characters.")
        salt = secrets.token_bytes(16)
        with self.change() as db:
            self.set_meta(db, "password", [salt.hex(), hash_password(password, salt)])
            db.execute("DELETE FROM sessions")  # A new password logs out every device

    def has_password(self):
        with self.open() as db:
            return self.get_meta(db, "password") is not None

    def log_in(self, password):
        """Returns the secret for the cookie, or None if the password is wrong."""
        with self.lock:  # Checking is slow on purpose, so only one at a time
            with self.open() as db:
                salt, expected = self.get_meta(db, "password")
            if not hmac.compare_digest(hash_password(password, bytes.fromhex(salt)), expected):
                return None
            token = secrets.token_urlsafe(32)
            with self.open() as db:
                db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
                db.execute("INSERT INTO sessions VALUES (?, ?)", (hash_token(token), time.time() + SESSION_DAYS * 86400))
            return token

    def is_logged_in(self, token):
        with self.open() as db:
            return db.execute("SELECT 1 FROM sessions WHERE token = ? AND expires > ?",
                              (hash_token(token), time.time())).fetchone() is not None

    # ---------- Backups ----------

    def backup(self, label=None):
        target = self.backups / f"tracker-{label or time.strftime('%Y-%m-%d')}.db"
        temporary = target.with_suffix(".tmp")
        temporary.unlink(missing_ok=True)
        with self.open() as db, contextlib.closing(sqlite3.connect(temporary)) as copy:
            db.backup(copy)
            copy.execute("DELETE FROM sessions")
            copy.commit()
        os.chmod(temporary, 0o600)
        temporary.replace(target)
        # Photos never change, so a link is a full copy that takes no space
        (self.backups / "photos").mkdir(exist_ok=True)
        for photo in self.notes.photos.glob("*.jpg"):
            if not (self.backups / "photos" / photo.name).exists():
                os.link(photo, self.backups / "photos" / photo.name)
        for old in sorted(self.backups.glob("tracker-????-??-??.db"))[:-KEPT_BACKUPS]:
            old.unlink()
        return target

    def restore(self, file):
        """Puts a backup back, with the photos and the pictures of marks that lie next to it. The state before is kept as its own backup."""
        with contextlib.closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)) as source:
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise Refused("This backup is damaged.")
            source.execute("SELECT 1 FROM feedback")
            before = self.backup("before-restore-" + time.strftime("%Y-%m-%d-%H%M%S"))
            with self.lock, self.open() as db:
                source.backup(db)
        for name, folder in (("photos/*.jpg", self.notes.photos), ("marks/*.png", self.marks.folder), ("marks/*.wav", self.marks.folder)):
            for picture in file.parent.glob(name):
                if not (folder / picture.name).exists():
                    shutil.copy2(picture, folder / picture.name)
        with self.open() as db:
            db.executescript(TABLES + review.TABLES + notes.TABLES + marks.TABLES + agents.TABLES + closing.TABLES)
        with self.change() as db:  # A new revision makes the running server read everything again
            self.review.adopt(db)
        return before
