"""Takes in files from the computer with the game.

What arrives: one line of JSON that lists the files, then their contents one after another, then DONE.
Nothing changes until everything has arrived, and a replaced or removed file goes to old/<date>/.
"""

import json
import os
import re
import shutil
from pathlib import PurePosixPath

DONE = b"DONE"
CHUNK = 1024 * 1024


def manifest(root):
    """Returns {path: signature} of everything in a folder."""
    result = {}
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            info = os.stat(path)
            result[os.path.relpath(path, root)] = f"{info.st_size}-{info.st_mtime_ns // 1000}"
    return result


def check(path):
    parts = PurePosixPath(path).parts
    if not parts or path.startswith("/") or ".." in parts or "\0" in path:
        raise ValueError(f"Not allowed: {path!r}")
    return path


def receive(source, data):
    header = json.loads(source.readline())
    if header["folder"] not in ("files", "small") or not re.fullmatch(r"[0-9-]+", header["stamp"]):
        raise ValueError("Not allowed")
    root = data / header["folder"]
    old = data / "old" / header["stamp"] if header["folder"] == "files" else None
    incoming = data / "incoming"
    shutil.rmtree(incoming, ignore_errors=True)
    incoming.mkdir()
    for number, (path, signature) in enumerate(header["send"].items()):
        check(path)
        size, changed = map(int, signature.split("-"))
        with (incoming / str(number)).open("wb") as file:
            while size:
                chunk = source.read(min(CHUNK, size))
                if not chunk:
                    raise ValueError("The connection ended too early. Nothing was changed.")
                file.write(chunk)
                size -= len(chunk)
        os.utime(incoming / str(number), ns=(changed * 1000, changed * 1000))
    if source.read(len(DONE)) != DONE:
        raise ValueError("The files changed while they were sent. Nothing was changed.")

    for path in header["remove"]:
        put_away(root, check(path), old)
    for number, path in enumerate(header["send"]):
        put_away(root, path, old)
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (incoming / str(number)).rename(root / path)
    incoming.rmdir()


def put_away(root, path, old):
    file = root / path
    if not file.is_file():
        return
    if old:
        (old / path).parent.mkdir(parents=True, exist_ok=True)
        file.rename(old / path)
    else:
        file.unlink()
    for folder in file.parents:
        if folder == root or any(folder.iterdir()):
            break
        folder.rmdir()
