"""Keeps old versions on the server, in the data folder and never on GitHub.

Small files go into a git repo that exists only there. Audio and films are too big for that:
when a sync replaces or removes one, the old file is kept in old/<date>/.
"""

import os
import subprocess

BIG_TYPES = (".wav", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg", ".opus", ".mp4", ".mov", ".webm")


def git(data, *arguments):
    command = ["git", "--git-dir", str(data / "history.git"), "--work-tree", str(data / "files"), *arguments]
    result = subprocess.run(command, cwd=data / "files", capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"git {arguments[0]} failed: {result.stderr.strip()}")
    return result.stdout


def prepare(data):
    if not (data / "history.git").exists():
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(data / "history.git")], check=True)
        git(data, "config", "core.bare", "false")
        git(data, "config", "user.name", "tracker")
        git(data, "config", "user.email", "tracker@localhost")
    if not (data / "code.git").exists():
        subprocess.run(["git", "init", "-q", "--bare", str(data / "code.git")], check=True)
        # Work that was replaced on a branch can still be found
        for key, value in (("core.logAllRefUpdates", "always"), ("gc.auto", "0")):
            subprocess.run(["git", "--git-dir", str(data / "code.git"), "config", key, value], check=True)


def snapshot(data, message):
    """Saves the current state of all small files, if anything changed."""
    big = [f":(exclude,icase,glob)**/*{kind}" for kind in BIG_TYPES]
    # -f: ignore rules inside the copied folders must not hide anything from the history
    git(data, "add", "-A", "-f", "--", ".", *big)
    if git(data, "status", "--porcelain", "--untracked-files=no"):
        git(data, "commit", "-q", "--no-verify", "-m", message)


def head(data):
    """The commit that holds the files as they are shown now."""
    try:
        return git(data, "rev-parse", "HEAD").strip()
    except (OSError, RuntimeError):
        return None  # Before the first sync


def kept_since(data):
    """When the history began. Older pictures don't exist."""
    try:
        return int(git(data, "log", "--max-parents=0", "--format=%ct").split()[0])
    except (OSError, RuntimeError, IndexError):
        return None


def file_at(data, commit, path):
    """The content of a file as it was in a commit, or None."""
    result = subprocess.run(["git", "--git-dir", str(data / "history.git"), "cat-file", "blob", f"{commit}:{path}"], capture_output=True)
    return result.stdout if result.returncode == 0 else None


def tidy_old(folder):
    """Small files are in the git history already, so only big ones stay in old/<date>/."""
    for root, _, names in os.walk(folder, topdown=False):
        for name in names:
            if not name.lower().endswith(BIG_TYPES):
                os.unlink(os.path.join(root, name))
        if not os.listdir(root):
            os.rmdir(root)
