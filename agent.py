#!/usr/bin/env python3
"""The command `tracker` for agents on the computer with the game. `tracker help` explains it.

It talks to the server over an ssh key of its own, which can do nothing but this. Without a connection it shows
the last copy and keeps what an agent wanted to write until the server can be reached.
"""

import base64
import contextlib
import json
import re
import secrets
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from game_tracker import connection
import sync

SETTINGS = sync.SETTINGS
PICTURE = re.compile(r"\{PICTURE ([0-9a-f]{32}) ([a-z0-9-]{1,100}\.(?:png|wav))\}")
AT_ONCE = 3  # Pictures asked for in one go, so a slow connection doesn't run into the time limit
KEPT_DAYS = 14  # Cut-outs that nobody asked for again are deleted. The server still has them
WRITING = ("add", "start", "hand", "done", "fix", "round", "report")


class Refused(Exception):
    """The server said no."""


def ask(settings, words):
    """Runs one command on the server and returns its text."""
    way = connection.find_way(settings, settings["agent_key"], "hello")
    command = words
    if not way:  # The tracker runs on this computer
        command = [settings["python"], settings["tracker"], *(["--settings", settings["tracker_settings"]] if settings["tracker_settings"] else []), "agent", *words]
    result = subprocess.run(connection.remote_command(way, settings["host"], command), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    if way and result.returncode == 255:
        raise connection.Unreachable(result.stderr.strip())
    if result.returncode:
        raise Refused((result.stderr.strip().splitlines() or ["The tracker didn't answer."])[-1])
    return result.stdout


def outbox(settings):
    return settings["state"] / "outbox"


def keep(settings, words):
    """Saved first, sent then: whatever happens in between, nothing is lost."""
    outbox(settings).mkdir(parents=True, exist_ok=True)
    file = outbox(settings) / f"{time.time():.6f}-{secrets.token_hex(4)}.json"
    sync.write_file(file, json.dumps({"words": words, "at": time.time()}))
    return file


def flush(settings):
    """Sends what waits, oldest first. Returns {file: (worked, text)}. Stops if the server can't be reached."""
    answers = {}
    for file in sorted(outbox(settings).glob("*.json")):
        try:
            entry = json.loads(file.read_text())
        except FileNotFoundError:
            continue  # Another session has just sent it
        if "refused" in entry:
            continue
        try:
            answers[file] = (True, ask(settings, entry["words"]))
        except Refused as problem:
            answers[file] = (False, str(problem))
            sync.write_file(file, json.dumps({**entry, "refused": str(problem)}))
        else:
            file.unlink(missing_ok=True)
    return answers


def role_of(words):
    for index, word in enumerate(words):
        if word.startswith("--role="):
            return word.partition("=")[2]
        if word == "--role":
            return words[index + 1] if index + 1 < len(words) else None
    return None


def explain(problem):
    """Why there is no connection. A wrong key must not look like being away from home."""
    if "Permission denied" in str(problem):
        return "THE SERVER REFUSES THE AGENTS' KEY. This isn't a connection problem: tell the user"
    if "Host key verification failed" in str(problem) or "REMOTE HOST IDENTIFICATION" in str(problem):
        return "A DIFFERENT DEVICE ANSWERS, or the server has a new key. If you are at home, tell the user"
    return "THE TRACKER CAN'T BE REACHED"


def refused_before(settings, role):
    """What was saved without a connection and refused later. Shown once, at the next brief of that role."""
    lines = []
    for file in sorted(outbox(settings).glob("*.json")):
        entry = json.loads(file.read_text())
        if "refused" in entry and role_of(entry["words"]) == role:
            lines.append(f"NOT DONE: tracker {' '.join(entry['words'][:3])} ... was refused: {entry['refused']}")
            file.unlink()
    return lines


def show(text):
    """Nothing that a terminal would obey."""
    print("".join(letter for letter in text if letter == "\n" or unicodedata.category(letter)[0] != "C").rstrip("\n"))


def copy(settings, problem):
    file = settings["game"] / settings["status_file"]
    if not file.exists():
        return f"{explain(problem)}. There is no copy on this computer either."
    minutes = (time.time() - file.stat().st_mtime) / 60
    age = f"{minutes:.0f} minutes" if minutes < 120 else f"{minutes / 60:.0f} hours" if minutes < 2880 else f"{minutes / 1440:.0f} days"
    return f"{explain(problem)}. This copy is {age} old. You can still write: it is saved here and sent later.\n{file.read_text(encoding='utf-8')}"


def with_pictures(settings, text):
    """Saves the pictures the text is about, and writes their paths into it."""
    folder = settings["marks"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for file in folder.iterdir():
        if time.time() - file.stat().st_mtime > KEPT_DAYS * 86400:
            file.unlink(missing_ok=True)
    # The start of the id tells a picture from an older one of the same spot
    files = {number: folder / f"{name[:-4]}-{number[:8]}{name[-4:]}" for number, name in PICTURE.findall(text)}
    for file in files.values():
        if file.exists():
            file.touch()
    missing = [number for number, file in files.items() if not file.exists()]
    with contextlib.suppress(Refused, connection.Unreachable, subprocess.TimeoutExpired):  # His words count more than the pictures
        groups = [[number] for number in missing if files[number].suffix == ".wav"]  # Sounds are big
        pictures = [number for number in missing if files[number].suffix != ".wav"]
        groups += [pictures[start:start + AT_ONCE] for start in range(0, len(pictures), AT_ONCE)]
        for group in groups:
            for number, content in json.loads(ask(settings, ["pictures", *group])).items():
                if number in files:
                    temporary = files[number].with_suffix(".tmp")
                    temporary.write_bytes(base64.b64decode(content))
                    temporary.replace(files[number])
    text = PICTURE.sub(lambda found: str(files[found[1]]) if files[found[1]].exists() else "(this picture is missing)", text)
    return text + ("\nSome pictures didn't arrive. The same command again fetches the rest.\n" if any(not file.exists() for file in files.values()) else "")


def write(settings, words):
    words = [*words, "--key", secrets.token_hex(16)]
    file = keep(settings, words)
    try:
        worked, text = flush(settings).get(file) or (False, "Another session is sending it.")
    except (connection.Unreachable, subprocess.TimeoutExpired) as problem:
        show(f"NOT SENT. {explain(problem)}. It is saved on this computer and goes out with the next tracker command or sync.")
        return 0
    if not worked:
        file.unlink(missing_ok=True)  # The caller reads it right now
        show(f"REFUSED: {text}")
        return 1
    show(text)
    if words[0] in ("round", "fix"):
        # So the files are there right away. If it can't run now, the next sync brings them.
        result = subprocess.run([sys.executable, Path(__file__).resolve().parent / "sync.py", "--settings", settings["file"]], capture_output=True, text=True)
        show("The newest files were sent." if result.returncode == 0 else f"It is saved, but the sync stopped: {(result.stderr.strip().splitlines() or ['?'])[-1]}")
    return 0


def main():
    words = sys.argv[1:] or ["help"]
    file = SETTINGS
    if words[0] == "--settings":
        file, words = Path(words[1]), words[2:]
    if not words or words[0] in ("--help", "-h"):
        words = ["help"]
    try:
        settings = sync.load_settings(file)
    except FileNotFoundError:
        print("The tracker isn't set up on this computer.")
        return 1
    settings["file"] = file.expanduser()
    if settings["host"] and not Path(settings["agent_key"]).is_file():
        print("The tracker isn't set up for agents on this computer: their key is missing.")
        return 1
    if words[0] in WRITING and "--key" not in words:
        return write(settings, words)
    try:
        flush(settings)
        text = ask(settings, words)
        if words[0] == "news" and "\nSEEN " in text:
            # Only now that it has arrived. If this fails, the same news come again, and none gets lost
            text, _, seen = text.rstrip("\n").rpartition("\nSEEN ")
            show(text)
            with contextlib.suppress(Refused, connection.Unreachable, subprocess.TimeoutExpired):
                ask(settings, ["seen", *seen.split()])
            return 0
        if words[0] == "marks":
            text = with_pictures(settings, text)
    except Refused as problem:
        show(f"REFUSED: {problem}")
        return 1
    except (connection.Unreachable, subprocess.TimeoutExpired) as problem:
        show(f"{explain(problem)}, so there may be news." if words[0] == "news" else f"{explain(problem)}. Marks can only be read with a connection." if words[0] == "marks" else copy(settings, problem))
        return 0
    show("\n".join([*(refused_before(settings, role_of(words)) if words[0] == "brief" else []), text]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
