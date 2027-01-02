#!/usr/bin/env python3
"""The tracker on the server. It only uses Python's standard library.

    tracker.py serve            start the website
    tracker.py set-password     choose the password (also logs out every device)
    tracker.py backup           copy the database, keeps the last 30 days
    tracker.py restore FILE     put a backup back; the state before is kept
    tracker.py tidy FILE        sort existing files into topics and rounds; --trial only shows it
    tracker.py import-notes FILE  fill in tasks and ideas from a list; --trial only shows it
    tracker.py edit-notes FILE  change areas and titles of entries from a list; --trial only shows it
    tracker.py link FILE        say what existing rounds and marks were made for; --trial only shows it
    tracker.py agent ...        the only command of the agents' ssh key
    tracker.py sync-...         used by sync.py on the computer with the game
"""

import argparse
import base64
import getpass
import json
import os
import re
import shlex
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path

from game_tracker import agents
from game_tracker import history
from game_tracker import receive
from game_tracker.marks import PICTURE_NAME
from game_tracker.server import TrackerServer
from game_tracker.notes import PHOTO_NAME
from game_tracker.review import Refused
from game_tracker.store import Store

SETTINGS = Path("~/.config/game-tracker/settings.toml")
DEFAULTS = {"project": "My game", "data": "~/game-tracker-data", "listen": "0.0.0.0", "port": 8765, "low_space_gb": 20,
            "allow_this_computer": False, "areas": ["Game", "Art", "Music", "SFX"], "old_areas": {}, "theme": {},
            "roles": ["planner", "art", "music", "builder", "other"], "reader_roles": ["builder"],
            "role_first": {"art": ["art"], "music": ["music", "effects"]}}


def load_settings(file):
    with file.expanduser().open("rb") as source:
        settings = DEFAULTS | tomllib.load(source)
    settings["data"] = Path(settings["data"]).expanduser()
    return settings


def status_text(store, settings):
    """The same text agents get from the server, as a copy for when it can't be reached."""
    since = time.time() - agents.FIRST_DAYS * 86400
    text = agents.Agents(store, settings).text(since, f"this copy always shows the last {agents.FIRST_DAYS} days")
    return f"Copy from {datetime.now():%Y-%m-%d %H:%M}. Every sync replaces this file.\n\n{text}"


def agent(store, settings, words):
    """One command of an agent. Over the agents' ssh key it stands in SSH_ORIGINAL_COMMAND, whatever was asked for."""
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if "SSH_ORIGINAL_COMMAND" in os.environ:
            words = shlex.split(os.environ["SSH_ORIGINAL_COMMAND"])
        print(agents.Agents(store, settings).run(words).rstrip("\n"))
    except ValueError:
        raise Refused("This command can't be read: a quote isn't closed.") from None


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
    return {"status": status_text(store, settings), "backup": newest.name,
            "photos": [photo.name for photo in store.notes.photos.glob("*.jpg")],
            "marks": [file.name for name in sorted(store.marks.sent_pictures()) for file in store.marks.folder.glob(f"{name}.*")]}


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
    for name in ("tidy", "import-notes", "edit-notes", "link"):
        command = commands.add_parser(name)
        command.add_argument("file", type=Path)
        command.add_argument("--trial", action="store_true")
    commands.add_parser("agent", add_help=False).add_argument("words", nargs=argparse.REMAINDER)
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
            case "tidy" | "import-notes" | "edit-notes" | "link":
                plan = json.loads(options.file.read_text(encoding="utf-8"))
                if not options.trial:
                    print(f"Saved {store.backup(f'before-{options.command}-' + time.strftime('%Y-%m-%d-%H%M%S'))}")
                print("\n".join({"tidy": store.review.tidy, "import-notes": store.notes.import_all, "edit-notes": store.notes.edit_all, "link": store.closing.import_links}[options.command](plan, options.trial)))
            case "sync-photo":
                folder = store.notes.photos if PHOTO_NAME.fullmatch(options.name) else store.marks.folder if PICTURE_NAME.fullmatch(options.name) else None
                if folder is None:
                    raise Refused("Not a photo.")
                print(json.dumps({"content": base64.b64encode((folder / options.name).read_bytes()).decode()}))
            case "agent":
                agent(store, settings, options.words)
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
