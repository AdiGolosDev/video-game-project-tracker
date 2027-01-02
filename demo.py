#!/usr/bin/env python3
"""Try the tracker with a made-up game, on this computer only. No settings, no password.

    demo.py                 everything is in a temporary folder and gone afterwards
    demo.py --folder PLACE  keep it there, and go on with it next time

There is no login, so it only answers this computer and refuses everything that was passed on by a tunnel or
another server. This can't be switched on for the real tracker: it exists only in this file.
"""

import sys

if sys.version_info < (3, 12):
    sys.exit(f"This needs Python 3.12 or newer, and this is {sys.version.split()[0]}. You get it from https://www.python.org/downloads/")

import argparse
import contextlib
import json
import os
import shutil
import signal
import tempfile
import threading
import time
import traceback
import webbrowser
from pathlib import Path

from game_tracker import receive
import sync
import tracker
from demo_game import songs, story
from game_tracker.server import Handler, TrackerServer
from game_tracker.store import Store

CODE = Path(__file__).resolve().parent
FILES = CODE / "demo_game/files"
PORT = 8770
MADE = "# Made by demo.py"
# What tunnels and other servers add to a request they pass on
PASSED_ON = ("forwarded", "x-forwarded", "x-real-ip", "x-original", "via", "cf-", "cdn-", "true-client-ip", "tailscale-", "ngrok-")


class DemoHandler(Handler):
    def guarded(self, action):
        port = self.server.server_port
        known = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
        if not known or any(name.lower().startswith(PASSED_ON) for name in self.headers):
            self.refuse(403, "The demo only answers the computer it runs on.")
            return
        super().guarded(action)

    def logged_in(self):
        return True


class DemoServer(TrackerServer):
    def __init__(self, settings, store):
        super().__init__({**settings, "listen": "127.0.0.1", "networks": ["127.0.0.0/8"], "hosts": ["127.0.0.1", "localhost"],
                          "allow_this_computer": True}, store)
        self.RequestHandlerClass = DemoHandler


def prepare(folder):
    """A new folder gets the demo's files and their story. Another one is only used if the demo made it."""
    settings = folder / "settings.toml"
    if settings.exists() and settings.read_text(encoding="utf-8").startswith(MADE):
        return settings
    if folder.exists() and any(folder.iterdir()):
        sys.exit(f"{folder} isn't empty, and the demo didn't make it. Choose a new folder.")
    shutil.copytree(FILES, folder / "files")
    songs.make(folder / "files/music/exports", folder / "small", folder / "files")
    settings.write_text(f'{MADE}\nproject = "Slime vs Dragon"\ndata = {json.dumps(str(folder))}\nlow_space_gb = 0\n'
                        'listen = "127.0.0.1"\nhosts = ["127.0.0.1", "localhost"]\nnetworks = ["127.0.0.0/8"]\n', encoding="utf-8")
    story.load(folder)
    return settings


def take_in(store, done):
    """What the sync does between two computers: new files appear, approved art moves. done: the state after the last time."""
    moves = store.for_sync()["moves"]
    files = receive.manifest(store.files)
    if (moves, files) == done:
        return done
    with contextlib.redirect_stdout(None):
        results = sync.move_art(store.files, moves, False)
    store.finish_sync(results)
    return store.for_sync()["moves"], receive.manifest(store.files)


def keep_up(store, done):
    before = None
    while True:
        time.sleep(1)
        try:
            now = receive.manifest(store.files)
            if now == before:  # Else a file is being written right now
                done = take_in(store, done)
            before = now
        except Exception:
            traceback.print_exc()


def start(settings, store, port):
    try:
        return DemoServer({**settings, "port": port or PORT}, store)
    except OSError:
        if port:
            sys.exit(f"Port {port} is in use. Choose another one with --port.")
        return DemoServer({**settings, "port": 0}, store)  # Any free one


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--folder", type=Path, help="keep everything in this folder")
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-browser", action="store_true", help="don't open the page")
    options = parser.parse_args()
    os.umask(0o077)
    for name in ("SIGTERM", "SIGHUP"):  # A closed window ends it like Ctrl+C, so its files are deleted, too
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    with contextlib.ExitStack() if options.folder else tempfile.TemporaryDirectory(prefix="tracker-demo-") as temporary:
        folder = (options.folder or Path(temporary)).expanduser().resolve()
        file = prepare(folder)
        settings = tracker.load_settings(file)
        store = Store(settings["data"])
        done = take_in(store, None)
        with start(settings, store, options.port) as server:
            address = f"http://127.0.0.1:{server.server_port}"
            print(f"The demo runs at {address} and only on this computer. Ctrl+C ends it"
                  f"{'.' if options.folder else ' and deletes its files.'}\n\nWhat an agent sees, in a second terminal:\n"
                  f'  "{sys.executable}" "{CODE / "tracker.py"}" --settings "{file}" agent brief --role art', flush=True)
            threading.Thread(target=keep_up, args=(store, done), daemon=True).start()
            if not options.no_browser:
                webbrowser.open(address)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nThe demo has ended.")


if __name__ == "__main__":
    main()
