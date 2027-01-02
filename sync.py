#!/usr/bin/env python3
"""Runs every few minutes on the computer with the game. It only uses Python's standard library.

    sync.py --trial     only show what would be copied, moved or written
    sync.py             do it
    sync.py --if-needed for the background job: does nothing while nobody works on the game

1. Fetches the ratings from the server.
2. Moves approved art, and only if it still is exactly what the user saw.
3. Writes the feedback.json files that the game's agents read.
4. Copies new files to the server. Nothing is ever copied back into the game's folder.
It stops instead of guessing when something looks wrong, and the tracker shows why.
"""

import argparse
import array
import base64
import fnmatch
import hashlib
import json
import math
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import traceback
from datetime import datetime
from pathlib import Path

from game_tracker import connection
from game_tracker import library
from game_tracker.connection import Unreachable
from game_tracker.library import DRAFT, POTENTIAL
from game_tracker.receive import CHUNK, DONE

SETTINGS = Path("~/.config/game-tracker/sync.toml")
DEFAULTS = {
    "state": "~/Library/Application Support/game-tracker",
    "marks": "~/.cache/game-tracker/marks",  # The cut-outs agents have looked at
    **connection.DEFAULTS,
    "python": "python3",
    "tracker": "tracker/tracker.py",
    "tracker_settings": "",
    "old_viewer_port": 0,
    "settle_seconds": 10,
    "code_history": False,
    "skip": [],
    "programs": [],  # Programs that count as work when they are open in the game's folder
}
# Never copied, whatever the settings say
PRIVATE = ("mcp.json", ".env*", "*.key", "*.pem", ".git")
SKIPPED = ("__pycache__", "node_modules", "venv", "*.import", "feedback.tmp")
BATCH = 200_000_000  # Bytes sent at once. After an interruption only the last part is sent again
BARS = 160
WAVE_RATE = 16000
COMPRESSED = (".wav", ".flac")
KEPT_BACKUPS = 60
# A background job doesn't know where Homebrew is
os.environ["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{os.environ.get('PATH', '/usr/bin:/bin')}"


class Stop(Exception):
    """The sync must not go on. The text is shown to the user."""


def load_settings(file):
    with file.expanduser().open("rb") as source:
        settings = DEFAULTS | tomllib.load(source)
    for key in ("game", "state", "marks"):
        settings[key] = Path(settings[key]).expanduser()
    for key in ("known_hosts", "agent_key"):
        if settings[key]:
            settings[key] = str(Path(settings[key]).expanduser())
    return settings


def run(command, **options):
    return subprocess.run(command, capture_output=True, text=True, **options)


class Server:
    def __init__(self, settings):
        self.host = settings["host"]
        self.way = connection.find_way(settings)
        self.command = [settings["python"], settings["tracker"]]
        if settings["tracker_settings"]:
            self.command += ["--settings", settings["tracker_settings"]]

    def full_command(self, arguments):
        return connection.remote_command(self.way, self.host, [*self.command, *arguments])

    def check(self, name, code, errors):
        if self.host and code == 255:
            raise Unreachable(errors.strip())
        if code:
            raise Stop(f"The server refused {name}: {errors.strip()[-500:]}")

    def ask(self, *arguments, data=None):
        result = run(self.full_command(arguments), input=json.dumps(data), timeout=600)
        self.check(arguments[0], result.returncode, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def send(self, folder, files, send, remove, stamp):
        """files: {path: file here}, send: {path: signature}. The server takes all of it or nothing."""
        header = {"folder": folder, "send": send, "remove": remove, "stamp": stamp}
        with tempfile.TemporaryFile("w+") as errors:
            process = subprocess.Popen(self.full_command(["sync-receive"]), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
            try:
                with process.stdin as pipe:
                    pipe.write(json.dumps(header).encode() + b"\n")
                    for path, signature in send.items():
                        left = int(signature.split("-")[0])
                        with files[path].open("rb") as source:
                            while left and (chunk := source.read(min(CHUNK, left))):
                                pipe.write(chunk)
                                left -= len(chunk)
                        if left or library.signature(files[path]) != signature:
                            break  # Without DONE the server throws this part away
                    else:
                        pipe.write(DONE)
            except BrokenPipeError:
                pass  # The server explains it in its error text
            process.wait()
            errors.seek(0)
            self.check("the files", process.returncode, errors.read())

    def address(self, path):
        return f"{self.host}:{path}" if self.host else str(path)


# ---------- Is a sync needed? ----------

def is_open(game, programs):
    """True if one of the programs is open for the game: started in its folder, or with its path."""
    found = []
    for line in run(["ps", "-xo", "pid=,args="]).stdout.splitlines():
        pid, _, arguments = line.strip().partition(" ")
        name = os.path.basename(arguments.split(" ")[0])
        # Helpers in the background stay when the window is long closed
        if name in programs and " __" not in arguments:
            if re.search(rf"[ =]{re.escape(str(game))}(/| |$)", arguments):
                return True
            found.append(pid)
    if not found:
        return False
    places = run(["lsof", "-a", "-d", "cwd", "-Fn", "-p", ",".join(found)]).stdout.splitlines()
    return any(Path(line[1:]).is_relative_to(game) for line in places if line.startswith("n"))


def fingerprint(game, signatures, code_history):
    """One value for the state of everything that is copied."""
    log = game / ".git/logs/HEAD"  # Changes with every commit
    return library.short_hash(signatures, library.signature(log) if code_history and log.exists() else None)


def is_needed(settings):
    game, last = settings["game"], settings["state"] / "last.txt"
    skip = [*settings["skip"], settings["status_file"]]
    files = choose_files(game, settings["folders"], settings["files"], skip)
    signatures = {path: library.signature(file) for path, file in files.items()}
    if any((settings["state"] / "outbox").glob("*.json")):
        return True  # Something an agent wrote without a connection
    if not last.exists() or last.read_text() != fingerprint(game, signatures, settings["code_history"]):
        return True
    return is_open(game, settings["programs"])


# ---------- Checks before anything changes ----------

def check_old_viewer(port):
    if port:
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise Stop("The old viewer is still running on this computer. Close it, or both would write ratings.")


def check_folders(game, folders, skip, copied, allow_shrink):
    for folder in folders:
        root = game / folder
        before = sum(1 for path in copied if path.startswith(f"{folder}/"))
        if not root.is_dir():
            raise Stop(f"The folder {folder} is missing. Nothing was copied.")
        now = len(choose_files(game, [folder], [], skip))
        if before and not now:
            raise Stop(f"The folder {folder} is suddenly empty. Nothing was copied.")
        if before >= 20 and now < before / 2 and not allow_shrink:
            raise Stop(f"The folder {folder} went from {before} to {now} files. If that is right, run the sync once with --allow-shrink.")


# ---------- Moving rated art ----------

def plan_move(found, move):
    """Returns (files to move, folder they are in, problem, try again later)."""
    target = move["target"]
    if target not in (DRAFT, POTENTIAL):
        raise Stop(f"The server asked for a move to {target!r}. That is never allowed.")
    other = DRAFT if target == POTENTIAL else POTENTIAL
    waiting = found.get((other, move["name"]), [])
    arrived = found.get((target, move["name"]), [])
    if library.is_seen(library.signatures(waiting), move["seen"]):
        for path in arrived:
            twin = next((file for file in waiting if file.name == path.name), None)
            if twin and not twin.samefile(path):
                return [], other, f"{target} already has {path.name}. Rename one of them first.", True
        return waiting, other, None, False
    if library.is_seen(library.signatures(arrived), move["seen"]):
        return [], target, None, False
    return [], other, "Not moved: the files changed after you looked at them.", False


def move_file(source, target):
    """Moves without ever replacing a file, even if another program creates it at this moment."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except FileExistsError:
        if not source.samefile(target):  # Else an earlier sync was interrupted right here
            raise
    source.unlink()


def move_art(game, moves, trial):
    results = []
    for move in moves:
        found = library.find_pieces(game)
        files, folder, problem, keep = plan_move(found, move)
        for path in files:
            target = game / "art" / move["target"] / path.relative_to(game / "art" / folder)
            print(f"move   {path.relative_to(game)} -> {target.relative_to(game)}")
            if trial:
                continue
            try:
                move_file(path, target)
            except FileExistsError:
                problem, keep = f"{move['target']} already has {path.name}. Rename one of them first.", True
                break
        if problem:
            print(f"stays  {move['name']}: {problem}")
        results.append({"id": move["id"], "problem": problem, "keep": keep})
    return results


# ---------- The feedback.json files ----------

def feedback_text(entries):
    """Exactly the format of the old viewer."""
    return json.dumps(entries, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def entries_for_game(game, area, feedback):
    """The game's agents compare rated_at with the time of the files. If a newer version existed here already
    when the user rated an older one elsewhere, rated_at is set just before the newer one, so it isn't taken for rated."""
    newer = {}
    for (folder, name), files in library.FIND[area](game).items():
        seen = feedback.get(name, {}).get("seen")
        if seen and folder not in (library.IN_USE, library.IN_GAME):
            last_seen = max(int(value.split("-")[1]) for value in seen.values())
            times = [path.stat().st_mtime for path in files if int(library.signature(path).split("-")[1]) > last_seen]
            if times:
                newer[name] = max(times)
    entries = {}
    for name, value in feedback.items():
        entry = entries[name] = dict(value["entry"])
        if name in newer and newer[name] <= entry.get("rated_at", 0):
            entry["rated_at"] = newer[name] - 0.001
    return entries


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def read_feedback(game):
    return {area: (game / file).read_text(encoding="utf-8") if (game / file).exists() else ""
            for area, file in library.FEEDBACK.items()}


def check_feedback(texts, written):
    for area, text in texts.items():
        if digest(text) not in written.get(area, []):
            raise Stop(f"{library.FEEDBACK[area]} was changed by something else than the sync. Nothing was overwritten.")


def write_file(file, text):
    # Write a second file, then swap: a crash can't leave a half-written one.
    temporary = file.with_suffix(".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(file)


# ---------- Small copies of songs ----------

def loudness(samples, rate):
    """The same bars the page draws: the average loudness of 160 parts."""
    size = len(samples) / BARS
    bars = []
    for bar in range(BARS):
        part = samples[int(bar * size):int((bar + 1) * size)]
        bars.append(math.sqrt(sum(value * value for value in part) / max(1, len(part))))
    loudest = max(*bars, 1)
    return {"bars": [round(bar / loudest, 4) for bar in bars], "duration": len(samples) / rate}


def make_wave(song):
    """From the first channel, as the page does it."""
    sound = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", song, "-map", "0:a:0", "-af", "pan=mono|c0=c0", "-ar", str(WAVE_RATE), "-f", "s16le", "-"],
        capture_output=True, check=True, timeout=300).stdout
    samples = array.array("h", sound)
    if not samples:
        raise ValueError("no sound in it")
    return loudness(samples, WAVE_RATE)


def make_small(game, folder, hot, trial):
    """Makes a small copy and a waveform per song, each only once per version."""
    wanted = set()
    for files in library.find_songs(game).values():
        song = files[0]
        if song in hot:
            continue
        key = library.small_id(song.relative_to(game).as_posix(), library.signature(song))
        kinds = ["json", "ogg"] if song.suffix.lower() in COMPRESSED else ["json"]
        wanted.update(f"{key}.{kind}" for kind in kinds)
        if all((folder / f"{key}.{kind}").exists() for kind in kinds):
            continue
        print(f"small  {song.relative_to(game)}")
        if trial:
            continue
        try:
            wave = make_wave(song)
            if "ogg" in kinds:
                temporary = folder / "new.tmp"
                subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", song, "-map", "0:a:0", "-map_metadata", "-1",
                                "-c:a", "libopus", "-b:a", "128k", "-f", "ogg", temporary], capture_output=True, check=True, timeout=300)
                temporary.replace(folder / f"{key}.ogg")
            (folder / f"{key}.json").write_text(json.dumps(wave))
        except (subprocess.SubprocessError, ValueError) as problem:
            print(f"       can't read this song: {problem}")
    if not trial:
        for file in folder.iterdir():
            if file.name not in wanted:
                file.unlink()


# ---------- Copying ----------

def choose_files(game, folders, patterns, skip):
    """Returns {path: file} of everything that is copied. Single files in patterns are copied even if skip has their folder."""
    def fits(name, names):
        return any(fnmatch.fnmatch(name, wanted) for wanted in names)

    never = (".*", *SKIPPED, *PRIVATE)
    skipped = {str(game / place) for place in skip}
    chosen = {}
    for folder in folders:
        # Skipped folders can be huge, so they aren't even opened
        for root, inner, names in os.walk(game / folder):
            inner[:] = sorted(name for name in inner if not fits(name, never) and os.path.join(root, name) not in skipped)
            for name in sorted(names):
                path = os.path.join(root, name)
                if not fits(name, never) and path not in skipped and not os.path.islink(path):
                    chosen[os.path.relpath(path, game)] = Path(path)
    for pattern in patterns:
        for path in sorted(game.glob(pattern)):
            if path.is_file() and not path.is_symlink() and not any(fits(part, PRIVATE) for part in path.relative_to(game).parts):
                chosen[path.relative_to(game).as_posix()] = path
    return chosen


def find_hot(files, seconds):
    """Files that are being written right now, with all files of the same piece. The next sync takes them."""
    limit = time.time() - seconds
    groups = {}
    for path in files:
        groups.setdefault(path.with_suffix(""), []).append(path)
    return {path for group in groups.values() if any(file.stat().st_mtime > limit for file in group) for path in group}


def copy_files(server, folder, files, copied, waiting, stamp, trial):
    """Makes the copy on the server the same as files. Paths in waiting stay as they are there.
    Returns {path: signature} of what is the same now."""
    wanted = {path: library.signature(file) for path, file in files.items() if path not in waiting}
    send = {path: signature for path, signature in wanted.items() if copied.get(path) != signature}
    remove = [path for path in copied if path not in wanted and path not in waiting]
    if folder == "files":
        for path in send:
            print(f"{'update' if path in copied else 'copy  '} {path}")
        for path in remove:
            print(f"remove {path} (only the copy; the old one is kept)")
    if trial:
        return wanted
    batch, size = {}, 0
    for path, signature in send.items():
        batch[path] = signature
        size += int(signature.split("-")[0])
        if size > BATCH:
            server.send(folder, files, batch, [], stamp)
            batch, size = {}, 0
    if batch or remove:
        server.send(folder, files, batch, remove, stamp)
    return wanted


def copy_code(server, game, data):
    """Sends every branch of the game's code, also what isn't on GitHub yet. Changes nothing in the game's folder."""
    result = run(["git", "-C", str(game), "push", "--quiet", "--no-verify", server.address(f"{data}/code.git"),
                  "+refs/heads/*:refs/heads/*", "refs/tags/*:refs/tags/*"], timeout=600,
                 env={**os.environ, "GIT_SSH_COMMAND": shlex.join(server.way or ["ssh"])})
    if result.returncode:
        print(f"The history of the game's code wasn't updated: {result.stderr.strip()[-300:]}")


def fetch_backup(server, name, folder):
    folder.mkdir(parents=True, exist_ok=True)
    if Path(name).name != name or (folder / name).exists():
        return
    temporary = folder / "new.tmp"
    temporary.write_bytes(base64.b64decode(server.ask("sync-backup")["content"]))
    temporary.replace(folder / name)
    for old in sorted(folder.glob("tracker-????-??-??.db"))[:-KEPT_BACKUPS]:
        old.unlink()


def fetch_photos(server, names, folder):
    """Photos aren't in the database, so they have their own copy next to its backups."""
    folder.mkdir(exist_ok=True)
    for name in names:
        if Path(name).name == name and not (folder / name).exists():
            temporary = folder / "new.tmp"
            temporary.write_bytes(base64.b64decode(server.ask("sync-photo", name)["content"]))
            temporary.replace(folder / name)


# ---------- All together ----------

def sync(settings, server, trial, allow_shrink):
    game, state = settings["game"], settings["state"]
    folders = settings["folders"]
    skip = [*settings["skip"], settings["status_file"]]  # The status is made on the server anyway
    check_old_viewer(settings["old_viewer_port"])
    if not trial:
        agent.flush(settings)
    begin = server.ask("sync-begin", *(["--trial"] if trial else []))
    check_folders(game, folders, skip, begin["files"], allow_shrink)

    written_file = state / "written.json"
    texts = read_feedback(game)
    if begin["imported"]:
        written = json.loads(written_file.read_text()) if written_file.exists() else {}
        check_feedback(texts, written)
    else:
        old = {area: json.loads(text or "{}") for area, text in texts.items()}
        for area, entries in old.items():
            print(f"import {library.FEEDBACK[area]}: {len(entries)} ratings and comments")
        begin["feedback"] = {area: {name: {"entry": entry, "seen": None} for name, entry in entries.items()} for area, entries in old.items()}
        if not trial:
            server.ask("sync-import", data=old)
            written = {area: [digest(text)] for area, text in texts.items()}
            write_file(written_file, json.dumps(written))

    results = move_art(game, begin["moves"], trial)
    for area, feedback in begin["feedback"].items():
        entries = entries_for_game(game, area, feedback)
        if entries == json.loads(texts[area] or "{}"):
            continue
        print(f"write  {library.FEEDBACK[area]}")
        if not trial:
            text = feedback_text(entries)
            check_feedback({area: read_feedback(game)[area]}, written)
            # Both are known for a moment, so an interruption right here isn't taken for somebody else's change
            written[area].append(digest(text))
            write_file(written_file, json.dumps(written))
            write_file(game / library.FEEDBACK[area], text)
            written[area] = [digest(text)]
            write_file(written_file, json.dumps(written))

    small = state / "small"
    small.mkdir(exist_ok=True)
    files = choose_files(game, folders, settings["files"], skip)
    hot = find_hot(files.values(), settings["settle_seconds"])
    make_small(game, small, hot, trial)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    # Small copies first, so a new song can be played as soon as it is shown
    copy_files(server, "small", {path.name: path for path in small.iterdir()}, begin["small"], (), stamp, trial)
    before = fingerprint(game, {}, settings["code_history"])
    copied = copy_files(server, "files", files, begin["files"], {path.relative_to(game).as_posix() for path in hot}, stamp, trial)
    if trial:
        print(f"write  {settings['status_file']}")
        return
    finish = server.ask("sync-finish", data={"moves": results, "stamp": stamp})
    write_file(game / settings["status_file"], finish["status"])
    fetch_backup(server, finish["backup"], state / "backups")
    fetch_photos(server, finish["photos"], state / "backups/photos")
    fetch_photos(server, finish["marks"], state / "backups/marks")
    if settings["code_history"]:
        copy_code(server, game, begin["data"])
    # Files that were left out because they are being written, or changed meanwhile, make this differ next time
    if before == fingerprint(game, {}, settings["code_history"]):
        write_file(state / "last.txt", fingerprint(game, copied, settings["code_history"]))


def main():
    global agent
    import agent  # It needs this file, too
    import fcntl  # Not on Windows, and only needed here
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--settings", type=Path, default=SETTINGS)
    parser.add_argument("--trial", action="store_true", help="change nothing, only show what would happen")
    parser.add_argument("--allow-shrink", action="store_true", help="accept once that many files are gone")
    parser.add_argument("--if-needed", action="store_true", help="end at once unless the game is open or a file changed")
    options = parser.parse_args()
    settings = load_settings(options.settings)
    settings["state"].mkdir(parents=True, exist_ok=True)
    server = None
    with (settings["state"] / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another sync is still running.")
            return
        try:
            if options.if_needed and not is_needed(settings):
                return
            server = Server(settings)
            sync(settings, server, options.trial, options.allow_shrink)
        except Unreachable as problem:
            print(f"The server can't be reached right now: {problem}")
        except Exception as problem:  # Whatever it is, he must see in the tracker that the sync doesn't work
            text = str(problem)
            if not isinstance(problem, Stop):
                traceback.print_exc()
                text = f"Unexpected error, {type(problem).__name__}: {text}"
            if server and not options.trial:
                try:
                    server.ask("sync-problem", data={"problem": text})
                except Exception:
                    traceback.print_exc()
            sys.exit(f"Stopped: {text}")


if __name__ == "__main__":
    main()
