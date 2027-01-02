"""What really happened to the sprites, songs and films of the demo: every round, and what their maker said about it.

story.json has the rows of the tracker's database as they were. Only the dates move, all by the same step: the last thing
happened when the demo starts. An agent's brief looks back three days, so it would be empty otherwise.
"""

import json
import os
import shutil
import time
from pathlib import Path

from game_tracker.store import Store

STORY = Path(__file__).resolve().parent / "story"
LONG_AGO = 1_600_000_000  # A number above this in a column for numbers is a time


def load(folder):
    story = json.loads((STORY / "story.json").read_text(encoding="utf-8"))
    for name, changed in story["files"].items():
        # A rating belongs to a file with exactly this size and time
        os.utime(folder / "files" / name, ns=(changed * 1000, changed * 1000))
    store = Store(folder)
    for picture in (STORY / "marks").iterdir():
        shutil.copy(picture, store.marks.folder)
    later = time.time() - story["until"]
    with store.change() as db:
        for table, rows in story["tables"].items():
            times = {row["name"] for row in db.execute(f"PRAGMA table_info({table})") if row["type"] == "REAL"}
            for row in rows:
                values = [value + later if name in times and value and value > LONG_AGO else value for name, value in row.items()]
                db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", values)
