#!/usr/bin/env python3
"""The tracker on the server. It only uses Python's standard library.

    tracker.py serve            start the website
    tracker.py set-password     choose the password (also logs out every device)
    tracker.py backup           copy the database, keeps the last 30 days
    tracker.py restore FILE     put a backup back; the state before is kept
    tracker.py tidy FILE        sort existing files into topics and rounds; --trial only shows it
    tracker.py import-notes FILE  fill in tasks and ideas from a list; --trial only shows it
    tracker.py sync-...         used by sync.py on the computer with the game
"""

import argparse
import base64
import getpass
import json
import os
import re
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path

import history
import receive
from server import TrackerServer
from notes import PHOTO_NAME, PRIORITIES
from review import Refused
from store import Store

SETTINGS = Path("~/.config/game-tracker/settings.toml")
DEFAULTS = {"project": "My game", "data": "~/game-tracker-data", "listen": "0.0.0.0", "port": 8765, "low_space_gb": 20,
            "allow_this_computer": False, "areas": ["Game", "Art", "Music"]}


def load_settings(file):
    with file.expanduser().open("rb") as source:
        settings = DEFAULTS | tomllib.load(source)
    settings["data"] = Path(settings["data"]).expanduser()
    return settings


def status_text(store, project):
    """A readable copy for the computer with the game, so agents can work without a connection."""
    lists = store.review.lists()
    lines = [f"# {project}: what the user said", "",
             f"Written by the tracker on {datetime.now():%Y-%m-%d %H:%M}. Don't edit: every sync replaces this file.",
             "All ratings and comments are in the feedback.json files.", ""]
    for area, topics in lists.items():
        waiting, stuck = [], []
        for topic in topics:
            for part in topic["rounds"]:
                if part["status"] == "review":
                    names = [item["name"] for item in part["pieces"] if item["needs"]]
                    waiting.append(f"- {topic['name']}, round {part['number']}: {', '.join(names)}")
                stuck += [f"- {item['name']}: {item['moving']}" for item in part["pieces"] if item.get("moving")]
        lines += [f"## {area.capitalize()}: {len(waiting)} waiting for review", *waiting, ""]
        if stuck:
            lines += ["Not moved yet:", *stuck, ""]
    lines += notes_text(store.notes.all())
    lines.append("## Newest ratings")
    with store.open() as db:
        rows = db.execute("SELECT * FROM feedback WHERE rated_at IS NOT NULL ORDER BY rated_at DESC LIMIT 30").fetchall()
    for row in rows:
        version = f", version {row['version']}" if row["version"] else ""
        comment = ": " + " ".join(row["comment"].split()) if row["comment"] else ""
        lines.append(f"- {datetime.fromtimestamp(row['rated_at']):%Y-%m-%d %H:%M} {row['area']} {row['name']}: **{row['rating']}**{version}{comment}")
    return "\n".join(lines) + "\n"


def notes_text(notes):
    lines = []
    parts = (
        ("Waiting for the user", lambda note: note["kind"] in ("task", "milestone") and note["state"] == "waiting" or note["state"] == "next" and note["need"]),
        ("Milestones running or next", lambda note: note["kind"] == "milestone" and note["state"] in ("now", "next")),
        ("Being worked on", lambda note: note["kind"] == "task" and note["state"] == "doing"),
        ("To do", lambda note: note["kind"] == "task" and note["state"] == "todo"),
        ("Open questions to the user", lambda note: note["kind"] == "question" and note["state"] == "open"),
    )
    for name, fits in parts:
        chosen = sorted(filter(fits, notes), key=lambda note: PRIORITIES.index(note["priority"]))
        if chosen:
            lines += [f"## {name}", *(f"- {note['title']}" + (f" (needs: {note['need']})" if note["need"] else "") for note in chosen), ""]
    return lines


def sync_begin(store, settings, options):
    if not options.trial:
        # Everything that is about to be replaced is in the history before anything changes.
        history.prepare(store.data)
        history.snapshot(store.data, "Before sync")
    return {"data": str(store.data.resolve()), **store.for_sync(),
            "files": receive.manifest(store.files), "small": receive.manifest(store.small)}


def sync_finish(store, settings, options):
    report = json.load(sys.stdin)
    history.snapshot(store.data, f"Sync {datetime.now():%Y-%m-%d %H:%M}")
    if re.fullmatch(r"[0-9-]+", report["stamp"]) and (store.data / "old" / report["stamp"]).exists():
        history.tidy_old(store.data / "old" / report["stamp"])
    store.finish_sync(report["moves"])
    newest = max(store.backups.glob("tracker-????-??-??.db"), default=None) or store.backup()
    return {"status": status_text(store, settings["project"]), "backup": newest.name,
            "photos": [photo.name for photo in store.notes.photos.glob("*.jpg")]}


def serve(store, settings):
    if not store.has_password():
        raise Refused("Choose a password first: tracker.py set-password")
    with TrackerServer(settings, store) as server:
        print(f"Tracker running on port {server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def set_password(store):
    password = getpass.getpass("New password: ")
    if getpass.getpass("Once more: ") != password:
        raise Refused("The two passwords are different. Nothing was changed.")
    store.set_password(password)
    print("Saved. Every device has to log in again.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--settings", type=Path, default=SETTINGS)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "set-password", "backup", "sync-import", "sync-receive", "sync-finish", "sync-backup", "sync-problem"):
        commands.add_parser(name)
    commands.add_parser("sync-begin").add_argument("--trial", action="store_true")
    commands.add_parser("sync-photo").add_argument("name")
    commands.add_parser("restore").add_argument("file", type=Path)
    for name in ("tidy", "import-notes"):
        command = commands.add_parser(name)
        command.add_argument("file", type=Path)
        command.add_argument("--trial", action="store_true")
    options = parser.parse_args()
    os.umask(0o077)
    settings = load_settings(options.settings)
    store = Store(settings["data"])
    try:
        match options.command:
            case "serve":
                serve(store, settings)
            case "set-password":
                set_password(store)
            case "backup":
                print(f"Saved {store.backup()}")
            case "restore":
                print(f"Restored. The state before is in {store.restore(options.file)}")
            case "tidy" | "import-notes":
                plan = json.loads(options.file.read_text(encoding="utf-8"))
                if not options.trial:
                    print(f"Saved {store.backup(f'before-{options.command}-' + time.strftime('%Y-%m-%d-%H%M%S'))}")
                print("\n".join((store.review.tidy if options.command == "tidy" else store.notes.import_all)(plan, options.trial)))
            case "sync-photo":
                if not PHOTO_NAME.fullmatch(options.name):
                    raise Refused("Not a photo.")
                print(json.dumps({"content": base64.b64encode((store.notes.photos / options.name).read_bytes()).decode()}))
            case "sync-begin":
                print(json.dumps(sync_begin(store, settings, options)))
            case "sync-import":
                store.import_feedback(json.load(sys.stdin))
            case "sync-receive":
                receive.receive(sys.stdin.buffer, store.data)
            case "sync-backup":
                newest = max(store.backups.glob("tracker-????-??-??.db"))
                print(json.dumps({"content": base64.b64encode(newest.read_bytes()).decode()}))
            case "sync-finish":
                print(json.dumps(sync_finish(store, settings, options)))
            case "sync-problem":
                store.sync_problem(json.load(sys.stdin)["problem"])
    except Refused as problem:
        sys.exit(str(problem))


if __name__ == "__main__":
    main()
