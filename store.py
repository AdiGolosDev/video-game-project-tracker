"""The database on the server: ratings, comments, waiting moves, logins, and a log of everything that was said."""

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from urllib.parse import quote

import library
from library import DRAFT, IN_GAME, IN_USE, POTENTIAL, RATINGS

SESSION_DAYS = 90
SAME_COMMENT = 600  # Seconds in which further typing counts as the same comment in the log
KEPT_BACKUPS = 30
FEEDBACK_FIELDS = ("comment", "rating", "rated_at", "version")

TABLES = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feedback (
    area TEXT NOT NULL, name TEXT NOT NULL,
    comment TEXT, rating TEXT, rated_at REAL, version TEXT,
    seen TEXT, -- The exact files the user saw: {"hydra.png": "size-time"}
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


class Refused(Exception):
    """A request that can't be done. The text is shown to the user."""


def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26).hex()


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def file_address(relative, value):
    # The version makes the browser fetch a file again once it changed.
    return f"/file/{quote(relative)}?v={value}"


class Store:
    def __init__(self, data):
        self.data = data
        self.files = data / "files"
        self.small = data / "small"
        self.backups = data / "backups"
        for folder in (data, self.files, self.small, self.backups):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.built_for = None
        self.items = {}
        self.details = {}
        with self.open() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(TABLES)

    @contextlib.contextmanager
    def open(self):
        db = sqlite3.connect(self.data / "tracker.db", timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def change(self):
        """One transaction: everything in it is saved, or nothing."""
        with self.lock, self.open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                self.set_meta(db, "revision", secrets.token_hex(8))
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    @staticmethod
    def get_meta(db, key, default=None):
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    @staticmethod
    def set_meta(db, key, value):
        db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value)))

    # ---------- What the page shows ----------

    def lists(self):
        """Returns {area: [items]}. Files only change through a sync, so they are only read after a change."""
        with self.lock, self.open() as db:
            revision = self.get_meta(db, "revision")
            if self.built_for is None or revision != self.built_for:
                self.build(db)
                self.built_for = revision or ""
            return self.items

    def build(self, db):
        self.items = {}
        self.details = {}
        moves = {row["name"]: row for row in db.execute("SELECT * FROM moves")}
        for area, find in library.FIND.items():
            rows = {row["name"]: row for row in db.execute("SELECT * FROM feedback WHERE area = ?", (area,))}
            found = find(self.files)
            items = []
            for (folder, name), files in found.items():
                try:
                    current = library.signatures(files)
                    changed = max(path.stat().st_mtime for path in files)
                except FileNotFoundError:
                    continue  # Just being replaced by a sync, which lists everything again at its end.
                row = rows.get(name)
                item = {
                    "folder": folder, "name": name, "files": [path.name for path in files], "changed": changed,
                    "state": library.short_hash(current),
                    "comment": (row["comment"] if row else None) or "",
                    "rating": row["rating"] if row else None,
                    "changed_since_rating": self.is_changed(row, current, changed),
                }
                if area == "art":
                    self.show_move(item, moves.get(name), current, found)
                self.add_addresses(area, item, files, current, row)
                items.append(item)
                self.details[area, item["folder"], name] = (folder, files, current, item["state"])
            items.sort(key=lambda item: item["changed"], reverse=True)
            self.items[area] = items

    @staticmethod
    def is_changed(row, current, changed):
        if row is None or row["rated_at"] is None:
            return False
        if row["seen"] is None:  # Rated in the old viewer, which only knew the time
            return changed > row["rated_at"]
        return not library.is_seen(current, json.loads(row["seen"]))

    @staticmethod
    def show_move(item, move, current, found):
        """A rated piece is shown in its new place right away, though its files move at the next sync."""
        if move is None or item["folder"] in (IN_USE, move["target"]):
            return
        if library.is_seen(current, json.loads(move["seen"])):
            item["moving"] = move["problem"] or "Its files move at the next sync."
            if (move["target"], item["name"]) not in found:
                item["folder"] = move["target"]

    def add_addresses(self, area, item, files, current, row):
        def address(path):
            return file_address(path.relative_to(self.files).as_posix(), current[path.name])

        if area == "art":
            previews = [path for path in files if path.suffix.lower() in library.PREVIEW_TYPES]
            best = min(previews, key=lambda path: library.PREVIEW_TYPES.index(path.suffix.lower()), default=None)
            item["preview"] = address(best) if best else None
        elif area == "music":
            item["preview"] = address(files[0])
            key = library.small_id(files[0].relative_to(self.files).as_posix(), current[files[0].name])
            for field, kind in (("small", "ogg"), ("wave", "json")):
                item[field] = f"/small/{key}.{kind}" if (self.small / f"{key}.{kind}").exists() else None
        else:
            about = files[0].parent / "about.json"
            try:
                texts = json.loads(about.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                texts = {}
            item["versions"] = [{"name": path.stem, "about": texts.get(path.stem, ""), "address": address(path)} for path in files]
            item["version"] = row["version"] if row else None

    def status(self):
        with self.open() as db:
            return {"last_sync": self.get_meta(db, "last_sync"), "sync_problem": self.get_meta(db, "sync_problem")}

    # ---------- What the user says ----------

    def comment(self, area, name, comment):
        if not isinstance(comment, str):
            raise Refused("A comment must be text.")
        with self.lock:
            self.lists()
            if not any(known == name for where, _, known in self.details if where == area):
                raise Refused(f"{name} is gone. Reload the page.")
            with self.change() as db:
                db.execute(
                    "INSERT INTO feedback (area, name, comment) VALUES (?, ?, ?) "
                    "ON CONFLICT (area, name) DO UPDATE SET comment = excluded.comment", (area, name, comment))
                # Comments are saved while he types. Only the last state of one sitting goes into the log.
                last = db.execute(
                    "SELECT * FROM events WHERE area = ? AND name = ? ORDER BY id DESC LIMIT 1", (area, name)).fetchone()
                if last and last["kind"] == "comment" and time.time() - last["at"] < SAME_COMMENT:
                    db.execute("DELETE FROM events WHERE id = ?", (last["id"],))
                self.log(db, "comment", area, name, {"comment": comment})

    def rate(self, area, folder, name, rating, state, version=None):
        if rating not in RATINGS:
            raise Refused(f"Unknown rating: {rating}")
        # The game loads these files, so a click must never change anything about them.
        if folder in (IN_USE, IN_GAME):
            raise Refused("What the game uses can only get comments.")
        with self.lock:
            self.lists()
            if (area, folder, name) not in self.details:
                raise Refused(f"{name} is no longer in {folder}. Reload the page.")
            actual, files, current, newest = self.details[area, folder, name]
            if state != newest:
                raise Refused(f"A newer version of {name} just arrived. Look at it, then rate it.")
            if area == "effects" and version not in [path.stem for path in files]:
                raise Refused(f"{name} has no version {version}. Reload the page.")
            # Discarded art is only marked and stays in draft. Nothing is ever deleted.
            target = POTENTIAL if rating == "approved" else DRAFT
            if area == "art" and actual != target:
                root = self.files / "art"
                for path in files:
                    if (root / target / path.relative_to(root / actual)).exists():
                        raise Refused(f"{target} already has {path.name}. Rename one of them first.")
            seen = json.dumps(current, sort_keys=True)
            now = time.time()
            with self.change() as db:
                db.execute(
                    "INSERT INTO feedback (area, name, rating, rated_at, version, seen) VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (area, name) DO UPDATE SET rating = excluded.rating, rated_at = excluded.rated_at, "
                    "version = excluded.version, seen = excluded.seen",
                    (area, name, rating, now, version if area == "effects" else None, seen))
                if area == "art":
                    # Also when it already is in the right place: a sync may be moving it at this moment.
                    db.execute("DELETE FROM moves WHERE name = ?", (name,))
                    db.execute("INSERT INTO moves (name, target, seen) VALUES (?, ?, ?)", (name, target, seen))
                row = db.execute("SELECT comment FROM feedback WHERE area = ? AND name = ?", (area, name)).fetchone()
                self.log(db, "rating", area, name, {
                    "rating": rating, "version": version, "comment": row["comment"], "seen": current})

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
                    unknown = set(entry) - set(FEEDBACK_FIELDS)
                    if area not in library.FIND or unknown:
                        raise Refused(f"Can't import {area}/{name}: unknown {', '.join(unknown) or 'area'}")
                    db.execute("INSERT INTO feedback (area, name, comment, rating, rated_at, version) VALUES (?, ?, ?, ?, ?, ?)",
                               (area, name, *(entry.get(field) for field in FEEDBACK_FIELDS)))
            self.set_meta(db, "imported", time.time())

    def for_sync(self):
        with self.open() as db:
            db.execute("BEGIN")  # Ratings and moves from the same moment
            feedback = {area: {} for area in library.FIND}
            for row in db.execute("SELECT * FROM feedback"):
                entry = {field: row[field] for field in FEEDBACK_FIELDS if row[field] is not None}
                feedback[row["area"]][row["name"]] = {
                    "entry": entry, "seen": json.loads(row["seen"]) if row["seen"] else None}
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
        for old in sorted(self.backups.glob("tracker-????-??-??.db"))[:-KEPT_BACKUPS]:
            old.unlink()
        return target

    def restore(self, file):
        """Puts a backup back. The state before is kept as its own backup."""
        with contextlib.closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)) as source:
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise Refused("This backup is damaged.")
            source.execute("SELECT 1 FROM feedback")
            before = self.backup("before-restore-" + time.strftime("%Y-%m-%d-%H%M%S"))
            with self.lock, self.open() as db:
                source.backup(db)
        with self.change():
            pass  # A new revision makes the running server read everything again
        return before
