#!/usr/bin/env python3
"""Puts one commit live, on the server and on the computer with the game together.

    python3 deploy/release.py COMMIT

Both get a fresh copy made from the commit, never from the working folder. The sync is paused meanwhile, and the
database gets a backup first. Made for macOS here and systemd on the server; other systems need other commands.
"""

import fcntl
import os
import subprocess
import sys
import time
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

from game_tracker import connection  # noqa: E402
import sync  # noqa: E402

APP = Path("~/.local/share/game-tracker/app").expanduser()
COMMAND = Path("~/.local/bin/tracker").expanduser()  # What agents call
JOB = "game-tracker.sync"
JOB_FILE = Path(f"~/Library/LaunchAgents/{JOB}.plist").expanduser()
# The backup doesn't use the new code, which could already change the database. The old code stays until the next release.
ON_SERVER = """set -e
umask 077
rm -rf ~/tracker.new && mkdir ~/tracker.new && tar -x -C ~/tracker.new
echo {commit} > ~/tracker.new/VERSION
python3 -c '
import os, pathlib, sqlite3, tomllib
settings = tomllib.loads(pathlib.Path("~/.config/game-tracker/settings.toml").expanduser().read_text())
data = pathlib.Path(settings.get("data", "~/game-tracker-data")).expanduser()
target = data / "backups" / "tracker-{label}.db"
sqlite3.connect(data / "tracker.db").backup(sqlite3.connect(target))
print("Saved", target)
'
systemctl --user stop tracker
rm -rf ~/tracker.previous && mv ~/tracker ~/tracker.previous && mv ~/tracker.new ~/tracker
systemctl --user start tracker
sleep 2
systemctl --user is-active tracker
"""


def run(command, **options):
    return subprocess.run(command, check=True, **options)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    commit = run(["git", "-C", CODE, "rev-parse", "--verify", "--short", f"{sys.argv[1]}^{{commit}}"], capture_output=True, text=True).stdout.strip()
    settings = sync.load_settings(sync.SETTINGS)
    way = connection.find_way(settings)
    package = run(["git", "-C", CODE, "archive", commit], capture_output=True).stdout
    job = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{job}/{JOB}"], capture_output=True)
    with (settings["state"] / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # Waits until a running sync is done
        script = ON_SERVER.format(commit=commit, label=f"before-{commit}-{time.strftime('%Y-%m-%d-%H%M%S')}")
        run([*way, settings["host"], script], input=package)
        new = APP.with_name("app.new")
        run(["rm", "-rf", new, APP.with_name("app.previous")])
        new.mkdir(parents=True)
        run(["tar", "-x", "-C", new], input=package)
        (new / "VERSION").write_text(commit + "\n")
        if APP.exists():
            APP.rename(APP.with_name("app.previous"))
        new.rename(APP)
        # With the full path of this Python: the one that comes with macOS is too old
        COMMAND.parent.mkdir(parents=True, exist_ok=True)
        COMMAND.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{APP}/agent.py" "$@"\n')
        COMMAND.chmod(0o755)
    print(f"Both run {commit}. This is what the next sync would do:", flush=True)
    run([sys.executable, APP / "sync.py", "--trial"])
    run(["launchctl", "bootstrap", job, JOB_FILE])
    print("The sync is on again.")


if __name__ == "__main__":
    main()
