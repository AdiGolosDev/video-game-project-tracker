"""Finds art, songs and sound effects in a project folder. Used on both computers, so both follow the same rules.

An art "piece" is all files with the same name in one folder, for example
enemies/dragon.aseprite + enemies/dragon.png. They are always moved together.
A song is one file in music/exports or music/in-game. Songs are never moved.
A sound effect is one folder in music/sfx/review: the same short film once per version of the sound
(A.mp4, B.mp4, ...), and about.json with a few words about each version.
"""

import hashlib
import json

DRAFT = "draft"
POTENTIAL = "finished-potential"
IN_USE = "finished-inuse"
EXPORTS = "exports"
IN_GAME = "in-game"
REVIEW = "review"
RATINGS = ("approved", "keep-working", "discard")
# What a browser can show, best first: a GIF also shows the animation.
PREVIEW_TYPES = (".gif", ".webp", ".png", ".jpg", ".jpeg", ".svg")
SONG_TYPES = (".wav", ".ogg", ".mp3", ".flac", ".m4a")
FILM_TYPE = ".mp4"
# "<song>_4x" is the same loop four times in a row, made for media players.
# The page repeats the single loop itself, so both files count as one song.
REPEATED = "_4x"

# Where each area keeps its shown folders and the ratings that agents read
ROOTS = {"art": "art", "music": "music", "effects": "music/sfx"}
SHOWN = {"art": (DRAFT, POTENTIAL, IN_USE), "music": (EXPORTS, IN_GAME), "effects": (REVIEW,)}
FEEDBACK = {area: f"{root}/feedback.json" for area, root in ROOTS.items()}


def visible_files(root):
    """All normal files below root, without hidden files and folders, and without links."""
    for path in sorted(root.rglob("*")):
        hidden = any(part.startswith(".") for part in path.relative_to(root).parts)
        if not hidden and not path.is_symlink() and path.is_file():
            yield path


def find_pieces(project):
    pieces = {}
    for folder in SHOWN["art"]:
        root = project / ROOTS["art"] / folder
        for path in visible_files(root):
            # Godot writes .import files next to images; they aren't art.
            if path.suffix != ".import":
                name = path.relative_to(root).with_suffix("").as_posix()
                pieces.setdefault((folder, name), []).append(path)
    return pieces


def find_songs(project):
    songs = {}
    for folder in SHOWN["music"]:
        root = project / ROOTS["music"] / folder
        for path in visible_files(root):
            if path.suffix.lower() in SONG_TYPES:
                name = path.relative_to(root).with_suffix("").as_posix().removesuffix(REPEATED)
                songs.setdefault((folder, name), []).append(path)
    for files in songs.values():
        files.sort(key=lambda path: (path.stem.endswith(REPEATED), SONG_TYPES.index(path.suffix.lower())))
    return songs


def find_effects(project):
    effects = {}
    root = project / ROOTS["effects"] / REVIEW
    for path in visible_files(root):
        if path.suffix == FILM_TYPE and path.parent.parent == root:
            effects.setdefault((REVIEW, path.parent.name), []).append(path)
    return effects


FIND = {"art": find_pieces, "music": find_songs, "effects": find_effects}


def signature(path):
    """Size and time of a file. Copies keep their time, so this is the same on both computers."""
    info = path.stat()
    return f"{info.st_size}-{info.st_mtime_ns // 1000}"


def signatures(files):
    return {path.name: signature(path) for path in files}


def is_seen(current, seen):
    """True if every file is exactly as the user saw it when he rated it."""
    return bool(current) and all(seen.get(name) == value for name, value in current.items())


def short_hash(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:20]


def small_id(relative, value):
    """Name of the small copy and the waveform of exactly this version of a song."""
    return short_hash(relative, value)
