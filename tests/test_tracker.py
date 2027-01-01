"""Runs the real website and the real sync against a made-up game in a temporary folder.

Run: python3 -m unittest discover tests        (needs git and ffmpeg)
"""

import array
import http.client
import io
import ipaddress
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import wave
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

import connection  # noqa: E402
import history  # noqa: E402
import library  # noqa: E402
import receive  # noqa: E402
import server  # noqa: E402
from server import TrackerServer  # noqa: E402
from review import Refused, split_name  # noqa: E402
from store import Store  # noqa: E402
import sync  # noqa: E402

PASSWORD = "made-up password"
OLD = 1_700_000_000  # When the made-up files were made


def put(file, content="x", at=OLD):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content if isinstance(content, bytes) else content.encode())
    os.utime(file, ns=(at * 10**9 + 123_456_789, at * 10**9 + 123_456_789))


def put_song(file, at=OLD):
    file.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(file), "wb") as song:
        song.setnchannels(1)
        song.setsampwidth(2)
        song.setframerate(48000)
        quiet, loud = (([volume] * 48 + [-volume] * 48) * 500 for volume in (100, 20000))  # One second each
        song.writeframes(array.array("h", quiet + loud).tobytes())
    os.utime(file, (at, at))


class TrackerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.game = self.root / "game"
        self.data = self.root / "data"
        put(self.game / "art/draft/enemies/slime.png", "slime 1")
        put(self.game / "art/draft/enemies/slime.aseprite", "slime source")
        put(self.game / "art/draft/enemies/slime.png.import", "godot")
        put(self.game / "art/finished-inuse/cat.png", "cat")
        put(self.game / "art/tools/secret.key", "key")
        put(self.game / "art/tools/make.py", "code")
        put(self.game / "art/tools/tmp/keep.png")
        put(self.game / "art/tools/tmp/scratch.png")
        put(self.game / ".omp/skills/draw/SKILL.md", "how to draw")
        put_song(self.game / "music/exports/waltz [v1].wav")
        put(self.game / "music/in-game/.gdignore", "")
        put_song(self.game / "music/in-game/theme.wav")
        put(self.game / "music/sfx/review/splash/A.mp4", "film A")
        put(self.game / "music/sfx/review/splash/B.mp4", bytes(range(200)))
        put(self.game / "music/sfx/review/splash/about.json", '{"A": "wet"}')
        put(self.game / "music/NOTES.md", "notes")
        put(self.game / ".omp/RULES.md", "rules")
        put(self.game / ".omp/mcp.json", "keys")
        put(self.game / "viewer/old.py", "old")
        put(self.game / "art/feedback.json", json.dumps(
            {"cat": {"comment": "süß"}, "gone": {"rating": "approved", "rated_at": 1798720552.8829389}},
            indent=2, ensure_ascii=False, sort_keys=True) + "\n")
        self.settings = self.root / "settings.toml"
        self.settings.write_text(f'project = "Demo"\ndata = "{self.data}"\n')
        self.write_sync_settings()
        self.store = Store(self.data)
        self.store.set_password(PASSWORD)

    def write_sync_settings(self, settle=0):
        (self.root / "sync.toml").write_text(f"""
game = "{self.game}"
state = "{self.root}/state"
python = "{sys.executable}"
tracker = "{CODE}/tracker.py"
tracker_settings = "{self.settings}"
settle_seconds = {settle}
status_file = "viewer/tracker-status.md"
folders = ["art", "music/exports", "music/in-game", "music/sfx", "viewer", ".omp/skills"]
files = ["music/*.md", ".omp/RULES.md", "art/tools/tmp/keep.png"]
skip = ["art/tools/tmp"]
""")

    def sync(self, *options, works=True):
        result = subprocess.run([sys.executable, CODE / "sync.py", "--settings", self.root / "sync.toml", *options],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, works, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def part(self, area, name):
        """The round that has this file."""
        return next((part for topic in self.store.review.lists()[area] for part in topic["rounds"]
                     if any(item["name"] == name for item in part["pieces"])), None)

    def item(self, area, name):
        part = self.part(area, name)
        return part and next(item for item in part["pieces"] if item["name"] == name)

    def rate(self, area, name, rating, **more):
        part = self.part(area, name)
        return self.store.review.say(part["id"], rating=rating, **{"token": part["token"], **more})

    def rate_file(self, area, name, rating, **more):
        item = self.item(area, name)
        return self.store.review.say(self.part(area, name)["id"], item["token"], rating, name=name, folder=item["folder"], **more)

    def comment(self, area, name, text):
        part = self.part(area, name)
        return self.store.review.say(part["id"], part["token"], comment=text)

    def draft(self, area, name, file=""):
        return self.store.review.drafts().get(self.part(area, name)["id"], {}).get(file)

    def topic(self, area, name):
        return next((topic for topic in self.store.review.lists()[area] if topic["name"] == name), None)

    def game_files(self):
        return {path.relative_to(self.game).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.game.rglob("*") if path.is_file()}

    def feedback(self, area="art"):
        return json.loads((self.game / library.FEEDBACK[area]).read_text())


class SyncTest(TrackerTest):
    def test_trial_changes_nothing(self):
        self.sync()
        self.rate("art", "enemies/slime", "approved")
        put(self.game / "art/draft/new.png")
        before = self.game_files()
        copied = sorted(self.data.rglob("files/**/*"))
        output = self.sync("--trial")
        self.assertIn("move   art/draft/enemies/slime.png -> art/finished-potential/enemies/slime.png", output)
        self.assertIn("art/draft/new.png", output)
        self.assertEqual(before, self.game_files())
        self.assertEqual(copied, sorted(self.data.rglob("files/**/*")))

    def test_first_sync_keeps_the_game_as_it_was(self):
        before = self.game_files()
        self.sync()
        after = self.game_files()
        after.pop("viewer/tracker-status.md")
        self.assertEqual(before, after)
        self.assertEqual(self.part("art", "cat")["last"]["comment"], "süß")
        copied = {path.relative_to(self.data / "files").as_posix() for path in (self.data / "files").rglob("*") if path.is_file()}
        self.assertIn(".omp/RULES.md", copied)
        self.assertIn("music/NOTES.md", copied)
        self.assertIn("art/tools/make.py", copied)
        self.assertLessEqual({"viewer/old.py", ".omp/skills/draw/SKILL.md", "art/tools/tmp/keep.png"}, copied)
        for private in (".omp/mcp.json", "art/tools/secret.key", "art/tools/tmp/scratch.png", "viewer/tracker-status.md", "art/draft/enemies/slime.png.import"):
            self.assertNotIn(private, copied)
        for path in ("art/draft/enemies/slime.png", "music/exports/waltz [v1].wav"):
            self.assertEqual(library.signature(self.game / path), library.signature(self.data / "files" / path))

    def test_approved_art_moves_and_comes_back(self):
        self.sync()
        self.rate("art", "enemies/slime", "approved")
        self.assertEqual(self.item("art", "enemies/slime")["folder"], "finished-potential")
        self.sync()
        moved = self.game / "art/finished-potential/enemies"
        self.assertEqual(sorted(path.name for path in moved.iterdir()), ["slime.aseprite", "slime.png"])
        self.assertTrue((self.game / "art/draft/enemies/slime.png.import").exists())
        self.assertEqual(self.feedback()["enemies/slime"]["rating"], "approved")
        self.assertEqual(set(self.feedback()["enemies/slime"]), {"rating", "rated_at"})
        item = self.item("art", "enemies/slime")
        self.assertFalse(item["changed_since_rating"] or "moving" in item)
        self.rate("art", "enemies/slime", "discard")
        self.sync()
        self.assertTrue((self.game / "art/draft/enemies/slime.png").exists())
        self.assertFalse((moved / "slime.png").exists())

    def test_rating_an_old_version_never_approves_the_new_one(self):
        self.sync()
        newer = OLD + 1000  # Made before the rating, but not sent yet
        put(self.game / "art/draft/enemies/slime.png", "slime 2", newer)
        self.rate("art", "enemies/slime", "approved")
        self.sync()
        self.assertTrue((self.game / "art/draft/enemies/slime.png").exists())
        self.assertFalse((self.game / "art/finished-potential/enemies/slime.png").exists())
        self.assertLess(self.feedback()["enemies/slime"]["rated_at"], (self.game / "art/draft/enemies/slime.png").stat().st_mtime)
        item = self.item("art", "enemies/slime")
        self.assertEqual(item["folder"], "draft")
        self.assertTrue(item["changed_since_rating"])

    def test_rating_something_that_was_just_replaced_is_refused(self):
        self.sync()
        token = self.part("art", "enemies/slime")["token"]
        put(self.game / "art/draft/enemies/slime.png", "slime 2", OLD + 1000)
        self.sync()
        with self.assertRaises(Refused):
            self.rate("art", "enemies/slime", "approved", token=token)

    def test_a_move_never_replaces_a_file(self):
        self.sync()
        self.rate("art", "enemies/slime", "approved")
        put(self.game / "art/finished-potential/enemies/slime.png", "another slime")
        self.sync()
        self.assertEqual((self.game / "art/draft/enemies/slime.png").read_text(), "slime 1")
        self.assertEqual((self.game / "art/finished-potential/enemies/slime.png").read_text(), "another slime")
        self.assertIn("already has slime.png", next(
            item["moving"] for item in self.part("art", "enemies/slime")["pieces"] if "moving" in item))
        (self.game / "art/finished-potential/enemies/slime.png").rename(self.game / "art/finished-potential/other.png")
        self.sync()
        self.assertEqual((self.game / "art/finished-potential/enemies/slime.png").read_text(), "slime 1")

    def test_an_interrupted_move_is_finished(self):
        self.sync()
        self.rate("art", "enemies/slime", "approved")
        target = self.game / "art/finished-potential/enemies"
        target.mkdir(parents=True)
        os.link(self.game / "art/draft/enemies/slime.png", target / "slime.png")
        self.sync()
        self.assertEqual(sorted(path.name for path in target.iterdir()), ["slime.aseprite", "slime.png"])
        self.assertFalse((self.game / "art/draft/enemies/slime.png").exists())

    def test_a_newer_rating_during_a_sync_wins(self):
        self.sync()
        self.rate("art", "enemies/slime", "approved")
        old = self.store.for_sync()["moves"][0]["id"]
        self.rate("art", "enemies/slime", "keep-working")
        self.store.finish_sync([{"id": old, "problem": None, "keep": False}])
        self.assertEqual([move["target"] for move in self.store.for_sync()["moves"]], ["draft"])

    def test_missing_empty_or_shrunken_folders_stop_everything(self):
        for number in range(30):
            put(self.game / f"art/draft/many/{number}.png")
        self.sync()
        away = self.root / "away"
        (self.game / "music/exports").rename(away)
        self.assertIn("missing", self.sync(works=False))
        (self.game / "music/exports").mkdir()
        self.assertIn("suddenly empty", self.sync(works=False))
        self.assertIn("suddenly empty", self.store.status()["sync_problem"])
        self.assertTrue((self.data / "files/music/exports/waltz [v1].wav").exists())
        (self.game / "music/exports").rmdir()
        away.rename(self.game / "music/exports")
        for path in (self.game / "art/draft/many").iterdir():
            path.unlink()
        self.assertIn("--allow-shrink", self.sync(works=False))
        self.sync("--allow-shrink")
        self.assertIsNone(self.store.status()["sync_problem"])

    def test_unexpected_errors_are_shown_too(self):
        self.sync()
        # The server answers without something this version needs
        fake = self.root / "tracker.py"
        fake.write_text(f"""import json, subprocess, sys
result = subprocess.run([sys.executable, "{CODE}/tracker.py", *sys.argv[1:]], stdin=sys.stdin, stdout=subprocess.PIPE)
if "sync-finish" in sys.argv:
    answer = json.loads(result.stdout)
    del answer["status"]
    print(json.dumps(answer))
else:
    sys.stdout.buffer.write(result.stdout)
sys.exit(result.returncode)
""")
        settings = self.root / "sync.toml"
        settings.write_text(settings.read_text().replace(f"{CODE}/tracker.py", str(fake)))
        self.assertIn("KeyError", self.sync(works=False))
        self.assertIn("KeyError: 'status'", self.store.status()["sync_problem"])
        self.write_sync_settings()
        self.sync()
        self.assertIsNone(self.store.status()["sync_problem"])

    def test_changes_by_others_to_the_ratings_are_not_overwritten(self):
        self.sync()
        put(self.game / "art/feedback.json", "{}\n")
        self.rate("art", "enemies/slime", "approved")
        self.assertIn("changed by something else", self.sync(works=False))
        self.assertEqual((self.game / "art/feedback.json").read_text(), "{}\n")
        self.assertTrue((self.game / "art/draft/enemies/slime.png").exists())

    def test_old_versions_are_kept(self):
        self.sync()
        put(self.game / "art/draft/enemies/slime.png", "slime 2", OLD + 5)
        old_song = (self.game / "music/exports/waltz [v1].wav").read_bytes()
        put(self.game / "music/exports/waltz [v1].wav", "new song", OLD + 5)
        self.sync()
        kept = [path for path in (self.data / "old").rglob("*") if path.is_file()]
        self.assertEqual([path.name for path in kept], ["waltz [v1].wav"])
        self.assertEqual(kept[0].read_bytes(), old_song)
        show = subprocess.run(["git", "--git-dir", self.data / "history.git", "log", "-p", "--text", "--", "art/draft/enemies/slime.png"],
                              capture_output=True, text=True).stdout
        self.assertIn("slime 1", show)
        names = subprocess.run(["git", "--git-dir", self.data / "history.git", "log", "--name-only", "--format="], capture_output=True, text=True).stdout
        self.assertNotIn(".wav", names)

    def test_files_being_written_wait(self):
        self.sync()
        self.write_sync_settings(settle=3600)
        (self.game / "art/draft/enemies/slime.png").write_text("half a sl")
        put(self.game / "art/draft/enemies/slime.aseprite", "new source", OLD + 5)
        self.sync()
        self.assertEqual((self.data / "files/art/draft/enemies/slime.png").read_text(), "slime 1")
        self.assertEqual((self.data / "files/art/draft/enemies/slime.aseprite").read_text(), "slime source")

    def test_songs_get_a_small_copy_and_a_waveform(self):
        self.sync()
        song = self.item("music", "waltz [v1]")
        bars = json.loads((self.data / song["wave"].lstrip("/")).read_text())
        self.assertEqual((len(bars["bars"]), bars["duration"]), (160, 2.0))
        self.assertLess(bars["bars"][10], 0.1)
        self.assertGreater(bars["bars"][150], 0.9)
        self.assertEqual((self.data / song["small"].lstrip("/")).read_bytes()[:4], b"OggS")


    def test_an_interrupted_copy_changes_nothing(self):
        self.sync()
        before = receive.manifest(self.data / "files")
        for path, content in (("art/draft/enemies/slime.png", b"new"), ("art/draft/enemies/slime.png", b"new-size"), ("../evil", b"new-sizeDONE")):
            header = {"folder": "files", "send": {path: "8-1"}, "remove": ["art/finished-inuse/cat.png"], "stamp": "1"}
            with self.assertRaises(ValueError):
                receive.receive(io.BytesIO(json.dumps(header).encode() + b"\n" + content), self.data)
        self.assertEqual(before, receive.manifest(self.data / "files"))
        self.assertFalse((self.data / "evil").exists())

    def test_a_backup_reaches_the_computer_with_the_game(self):
        self.sync()
        self.assertEqual([path.read_bytes()[:6] for path in (self.root / "state/backups").glob("*.db")], [b"SQLite"])

    def test_the_status_file_tells_what_was_said(self):
        self.sync()
        status = self.game / "viewer/tracker-status.md"
        art = status.read_text().split("## Art:")[1].split("\n## ")[0]
        self.assertIn("- Slime, round 1: enemies/slime", art.splitlines())
        self.rate("art", "enemies/slime", "keep-working", comment="Too flat.\nMore shine.")
        self.rate("effects", "splash", "approved", version="B")
        self.sync()
        text = status.read_text()
        art = text.split("## Art:")[1].split("\n## ")[0]
        self.assertNotIn("enemies/slime", art)
        ratings = text.split("## Newest ratings")[1].splitlines()
        slime = next(line for line in ratings if " enemies/slime: " in line)
        self.assertIn("**keep-working**", slime)
        self.assertIn("Too flat. More shine.", slime)
        splash = next(line for line in ratings if " splash: " in line)
        self.assertIn("**approved**, version B", splash)


    def test_the_background_job_only_works_when_needed(self):
        def job():
            return self.sync("--if-needed")

        def open_program(place, *arguments):
            program = subprocess.Popen(["FakeEditor", "60", *arguments], executable="/bin/sleep", cwd=place, stderr=subprocess.DEVNULL)
            self.addCleanup(program.wait)
            self.addCleanup(program.kill)
            return program

        def quiet():
            before = self.store.status()["last_sync"]
            job()
            return self.store.status()["last_sync"] == before

        with (self.root / "sync.toml").open("a") as file:
            file.write('programs = ["FakeEditor"]\n')
        job()
        self.assertTrue(quiet())
        open_program(self.root)  # Another project
        self.assertTrue(quiet())
        put(self.game / "art/draft/new.png")
        self.assertFalse(quiet())
        self.assertTrue(quiet())
        (self.game / "art/draft/new.png").unlink()
        self.assertFalse(quiet())
        self.assertTrue(quiet())
        program = open_program(self.game)
        self.assertFalse(quiet())
        program.kill()
        program.wait()
        self.assertTrue(quiet())
        put(self.game / "art/draft/being-written.png")
        self.write_sync_settings(settle=10**9)
        job()
        self.write_sync_settings()
        self.assertFalse(quiet())  # What had to wait isn't forgotten


class ConnectionTest(unittest.TestCase):
    def test_home_first_and_only_with_the_right_key(self):
        with tempfile.TemporaryDirectory() as folder:
            ssh = Path(folder, "ssh")
            ssh.write_text(f'''#!/bin/sh
echo "$@" >> {folder}/calls
case "$*" in
  *HostName=home-works*|*HostName=away-works*) exit 0;;
  *HostName=stranger*) echo "Host key verification failed." >&2; exit 255;;
  *) echo "timed out" >&2; exit 255;;
esac
''')
            ssh.chmod(0o700)
            with unittest.mock.patch.dict(os.environ, PATH=f"{folder}:{os.environ['PATH']}"):
                def way(*addresses):
                    settings = {"host": "server", "addresses": addresses, "known_hosts": "/keys"}
                    return " ".join(connection.find_way(settings))

                self.assertIn("HostName=home-works", way("home-works", "away-works"))
                self.assertNotIn("away-works", Path(folder, "calls").read_text())
                for home in ("stranger", "nobody"):
                    self.assertIn("HostName=away-works", way(home, "away-works"))
                with self.assertRaisesRegex(connection.Unreachable, "stranger: Host key verification failed"):
                    way("stranger", "nobody")
                for call in Path(folder, "calls").read_text().splitlines():
                    self.assertIn("StrictHostKeyChecking=yes", call)
                    self.assertIn("HostKeyAlias=game-tracker-server", call)


class ReviewTest(TrackerTest):
    def put_rounds(self):
        for name in ("idle", "hurt", "attack"):
            put(self.game / f"art/draft/enemies/troll_v1_{name}.png", f"troll 1 {name}")
        put_films = (self.game / "music/sfx/review/splash_v2/A.mp4", self.game / "music/sfx/review/splash_v2/B.mp4")
        for film in put_films:
            put(film, "film 2")
        self.sync()

    def troll(self, name):
        return f"enemies/troll_v1_{name}"

    def places(self):
        """Where the troll's files are in the game: {name: folder}."""
        return {path.stem.rpartition("_")[2]: path.relative_to(self.game / "art").parts[0] for path in (self.game / "art").rglob("troll_*.png")}

    def test_only_v_and_a_number_is_a_round(self):
        for name in ("items/d4_roll", "items/d20_roll", "enemies/dragon_head6", "items/overview_batch2", "items/overview_9",
                     "cards/gold_overview_0_3", "ui/valve_view", "ui/x_v", "ui/x_version2", "a_v2/b"):
            self.assertEqual(split_name(name), (name, None))
        self.assertEqual(split_name("enemies/dragon_v12_idle_big"), ("enemies/dragon", 12))
        self.assertEqual(split_name("typing_v3"), ("typing", 3))

    def test_one_verdict_for_the_whole_round(self):
        self.put_rounds()
        self.rate_file("art", self.troll("hurt"), "discard", comment="too red")
        part = self.part("art", self.troll("idle"))
        self.assertEqual(part["applies_to"], [self.troll("attack"), self.troll("idle")])
        self.assertEqual(part["status"], "review")
        self.rate("art", self.troll("idle"), "approved", comment="great")
        self.sync()
        self.assertEqual(self.places(), {"idle": "finished-potential", "attack": "finished-potential", "hurt": "draft"})
        said = self.feedback()
        self.assertEqual((said[self.troll("idle")]["comment"], said[self.troll("hurt")]["comment"]), ("great", "too red"))
        self.assertEqual(self.part("art", self.troll("idle"))["status"], "approved")
        # A later verdict for the round leaves his exception alone, too
        self.rate("art", self.troll("idle"), "keep-working")
        self.assertEqual(self.item("art", self.troll("hurt"))["rating"], "discard")

    def test_one_blocked_file_stops_all_and_is_named(self):
        self.put_rounds()
        put(self.game / f"art/finished-potential/{self.troll('hurt')}.png", "another troll")
        self.sync()
        with self.assertRaisesRegex(Refused, "troll_v1_hurt.png.*troll_v1_hurt another verdict on its own"):
            self.rate("art", self.troll("idle"), "approved")
        self.assertIsNone(self.item("art", self.troll("idle"))["rating"])
        self.assertEqual(self.store.for_sync()["moves"], [])
        part = self.part("art", self.troll("hurt"))
        draft = next(item for item in part["pieces"] if item["name"] == self.troll("hurt") and item["folder"] == "draft")
        self.store.review.say(part["id"], draft["token"], "keep-working", name=draft["name"], folder="draft")
        self.rate("art", self.troll("idle"), "approved")
        self.sync()
        self.assertEqual((self.game / "art/draft/enemies/troll_v1_hurt.png").read_text(), "troll 1 hurt")
        self.assertTrue((self.game / "art/finished-potential/enemies/troll_v1_idle.png").exists())

    def test_a_new_round_replaces_the_open_one_before(self):
        self.put_rounds()
        self.rate("effects", "splash", "keep-working", version="A", comment="wetter")
        put(self.game / "music/sfx/review/splash_v3/A.mp4", "film 3")
        put(self.game / "art/draft/enemies/troll_v2_idle.png", "troll 2")
        self.sync()
        self.assertEqual([(part["number"], part["status"]) for part in self.topic("effects", "Splash")["rounds"]],
                         [(3, "review"), (2, "replaced"), (1, "replaced")])
        self.assertEqual([part["status"] for part in self.topic("art", "Troll")["rounds"]], ["review", "replaced"])
        self.assertEqual(self.feedback("effects")["splash"]["rating"], "keep-working")

    def test_approved_rounds_are_never_replaced(self):
        self.put_rounds()
        self.rate("art", self.troll("idle"), "approved")
        put(self.game / "art/draft/enemies/troll_v2_idle.png", "troll 2")
        self.sync()
        self.assertEqual([part["status"] for part in self.topic("art", "Troll")["rounds"]], ["review", "approved"])

    def test_late_files_join_their_round(self):
        self.put_rounds()
        self.rate("art", self.troll("idle"), "approved", comment="great")
        put(self.game / "art/draft/enemies/troll_v1_flee.png", "troll 1 flee")
        self.sync()
        part = self.part("art", self.troll("flee"))
        self.assertEqual((part["status"], part["applies_to"], len(part["pieces"])), ("review", [self.troll("flee")], 4))
        self.assertEqual(part["last"]["comment"], "great")
        self.rate("art", self.troll("flee"), "discard")
        self.assertEqual(self.item("art", self.troll("idle"))["rating"], "approved")

    def test_a_rework_under_the_same_name_keeps_the_old_comment_with_the_old_version(self):
        self.sync()
        self.rate("art", "enemies/slime", "keep-working", comment="rounder")
        self.sync()
        put(self.game / "art/draft/enemies/slime.png", "slime 2", OLD + 50)
        self.sync()
        part = self.part("art", "enemies/slime")
        self.assertEqual((part["status"], part["last"]["comment"]), ("review", "rounder"))
        self.rate("art", "enemies/slime", "approved")
        self.assertEqual(self.topic("art", "Slime") and [
            (line["kind"], line.get("comment"), line.get("rating")) for line in self.store.review.history(self.topic("art", "Slime")["id"])["rounds"][0]["lines"]],
            [("said", None, "approved"), ("changed", None, None), ("said", "rounder", "keep-working")])
        with self.store.open() as db:
            entry = db.execute("SELECT * FROM entries WHERE comment = 'rounder'").fetchone()
        seen = json.loads(entry["seen"])["enemies/slime"]
        old = history.git(self.data, "show", f"{entry['snapshot']}:art/{seen['folder']}/enemies/slime.png")
        self.assertEqual(old, "slime 1")
        self.sync()
        said = self.feedback()["enemies/slime"]
        self.assertNotIn("comment", said)
        self.assertEqual([(line["comment"], line["rating"]) for line in said["earlier"]], [("rounder", "keep-working")])

    def test_a_comment_without_a_verdict(self):
        self.sync()
        self.rate("art", "enemies/slime", "approved", comment="nice")
        self.sync()
        self.assertNotIn("commented_at", self.feedback()["enemies/slime"])
        self.comment("art", "enemies/slime", "but less green")
        self.comment("art", "cat", "bigger")
        self.sync()
        said = self.feedback()
        slime = said["enemies/slime"]
        self.assertEqual((slime["rating"], slime["comment"], slime["earlier"][0]["comment"]), ("approved", "but less green", "nice"))
        self.assertGreater(slime["commented_at"], slime["rated_at"])
        self.assertEqual(said["cat"], {"comment": "bigger", "earlier": [{"comment": "süß"}]})
        with self.assertRaises(Refused):
            self.comment("art", "cat", "  ")
        # If the server's database is lost, the files bring everything back
        (self.data / "tracker.db").rename(self.data / "lost.db")
        for rest in self.data.glob("tracker.db-*"):
            rest.unlink()
        texts = [(self.game / file).read_text() for file in library.FEEDBACK.values() if (self.game / file).exists()]
        self.store = Store(self.data)
        self.sync()
        self.assertEqual(texts, [(self.game / file).read_text() for file in library.FEEDBACK.values() if (self.game / file).exists()])

    def test_undo_brings_everything_back(self):
        self.put_rounds()
        self.rate("art", self.troll("idle"), "approved", comment="first")
        self.sync()
        before = self.feedback()
        entry = self.rate("art", self.troll("idle"), "discard", comment="oh no")
        self.assertIsNone(self.draft("art", self.troll("idle")))
        self.store.review.undo(entry)
        self.assertEqual(self.draft("art", self.troll("idle")), "oh no")
        self.assertEqual(self.part("art", self.troll("idle"))["status"], "approved")
        self.sync()
        self.assertEqual(before, self.feedback())
        with self.assertRaises(Refused):
            self.store.review.undo(entry)
        older = self.rate("effects", "splash_v2", "approved", version="A")
        self.assertEqual(self.part("effects", "splash")["status"], "replaced")
        self.store.review.undo(older)
        self.assertEqual(self.part("effects", "splash")["status"], "replaced")  # The new round did that, not the verdict
        newer = self.comment("effects", "splash_v2", "one")
        self.comment("effects", "splash_v2", "two")
        with self.assertRaises(Refused):
            self.store.review.undo(newer)

    def test_undo_during_and_after_a_sync_never_splits_a_round(self):
        self.put_rounds()
        put(self.game / "art/draft/enemies/troll_v1_idle.aseprite", "source")
        self.sync()
        for moved in range(4):  # So many files were already moved when he pressed undo
            entry = self.rate("art", self.troll("idle"), "approved")
            begin = self.store.for_sync()
            results = sync.move_art(self.game, begin["moves"][:moved], False)
            self.store.review.undo(entry)
            self.store.finish_sync(results)
            self.sync()
            self.assertEqual(set(self.places().values()), {"draft"}, moved)
            self.assertTrue((self.game / "art/draft/enemies/troll_v1_idle.aseprite").exists())
            self.assertEqual(self.part("art", self.troll("idle"))["status"], "review")
            self.assertNotIn("moving", self.item("art", self.troll("idle")))

    def test_two_folders_with_the_same_name(self):
        put(self.game / "art/draft/cat.png", "new cat")
        self.sync()
        self.assertEqual(self.item("art", "cat")["folder"], "draft")
        self.rate_file("art", "cat", "discard")
        places = {item["folder"]: (item["rating"], item["changed_since_rating"]) for item in self.part("art", "cat")["pieces"]}
        self.assertEqual(places, {"draft": ("discard", False), "finished-inuse": (None, False)})

    def test_hints_never_join_by_themselves(self):
        self.sync()
        for name in ("golem_idle", "golem_hurt", "golem_attack", "cat_hat"):
            put(self.game / f"art/draft/enemies/{name}.png", name)
        self.sync()
        self.assertEqual(self.part("art", "enemies/golem_idle")["pieces"][0]["name"], "enemies/golem_idle")
        hint = self.part("art", "enemies/golem_idle")["hint"]
        self.assertEqual((len(hint["rounds"]), hint["topic"], hint["name"]), (3, None, "Golem"))
        self.assertNotIn("hint", self.part("art", "enemies/cat_hat"))
        put(self.game / "art/draft/enemies/golem_flee.png", "golem_flee")
        self.sync()  # The next sync, within the hour
        hint = self.part("art", "enemies/golem_idle")["hint"]
        self.assertEqual(len(hint["rounds"]), 4)
        self.store.review.join(hint["rounds"], name=hint["name"])
        self.assertEqual(len(self.topic("art", "Golem")["rounds"][0]["pieces"]), 4)
        put(self.game / "art/draft/enemies/golem_stone_idle.png", "another golem")
        self.sync()
        hint = self.part("art", "enemies/golem_stone_idle")["hint"]
        self.assertEqual((hint["topic"], hint["name"]), (self.topic("art", "Golem")["id"], "Golem"))
        self.store.review.join(hint["rounds"], hint["topic"])
        self.assertEqual([(part["number"], part["status"]) for part in self.topic("art", "Golem")["rounds"]], [(2, "review"), (1, "replaced")])
        put(self.game / "art/draft/enemies/golem_ice.png", "one more")
        self.sync()
        self.store.review.leave_alone(self.part("art", "enemies/golem_ice")["hint"]["rounds"])
        self.assertNotIn("hint", self.part("art", "enemies/golem_ice"))

    def test_split_and_put_aside(self):
        self.put_rounds()
        self.rate("art", self.troll("idle"), "keep-working", comment="all of them")
        part = self.part("art", self.troll("idle"))
        new = self.store.review.split(part["id"], [self.troll("hurt")], "")
        self.assertEqual(self.part("art", self.troll("hurt"))["last"]["comment"], "all of them")
        self.assertEqual(self.part("art", self.troll("idle"))["applies_to"], [self.troll("attack"), self.troll("idle")])
        self.store.review.set_state(new, "aside")
        self.assertEqual(self.part("art", self.troll("hurt"))["status"], "aside")
        self.sync()
        self.assertEqual(self.part("art", self.troll("hurt"))["status"], "aside")
        put(self.game / f"art/draft/{self.troll('hurt')}.png", "reworked", OLD + 9)
        self.sync()
        self.assertEqual(self.part("art", self.troll("hurt"))["status"], "review")

    def test_old_databases_move_over_and_back(self):
        put(self.game / "art/draft/enemies/troll_v1.png")
        put(self.game / "art/draft/enemies/troll_v2.png")
        self.sync()
        self.rate("art", "enemies/troll_v2", "keep-working", comment="ok")
        self.sync()
        before = self.store.for_sync()["feedback"]
        with self.store.open() as db:  # As the version without rounds left it
            for table in ("drafts", "entries", "pieces", "rounds", "topics"):
                db.execute(f"DROP TABLE {table}")
        self.store = Store(self.data)
        self.assertEqual(before, self.store.for_sync()["feedback"])
        self.assertEqual([len(topic["rounds"]) for topic in self.store.review.lists()["art"]], [1] * 4)
        self.assertIsNone(self.item("art", "gone"))
        self.assertIn("gone", self.feedback())
        # The old version rated something meanwhile: nothing is lost when the new one comes back
        with self.store.change() as db:
            db.execute("UPDATE feedback SET rating = 'discard', rated_at = rated_at + 5, comment = NULL WHERE name = 'enemies/troll_v2'")
        self.store = Store(self.data)
        lines = self.store.review.history(self.topic("art", "Troll v2")["id"])["rounds"][0]["lines"]
        self.assertEqual([line["rating"] for line in lines], ["discard", "keep-working"])

    def test_tidying_up(self):
        for name in ("old", "older", "new"):
            put(self.game / f"art/draft/cards/{name}.png", name)
        self.sync()
        self.rate("art", "cards/old", "keep-working")
        self.rate("art", "cards/new", "keep-working")
        plan = {"art": [{"topic": "The Card", "rounds": [
            {"files": ["cards/old", "cards/older"], "state": "replaced", "main": "cards/older"}, {"files": ["cards/new"]}]}]}
        before, moves = self.store.for_sync()["feedback"], self.store.for_sync()["moves"]
        self.store.review.tidy(plan, trial=True)
        self.assertIsNone(self.topic("art", "The Card"))
        self.store.review.tidy(plan, trial=False)
        self.assertEqual([(part["status"], part["main"]) for part in self.topic("art", "The Card")["rounds"]],
                         [("keep-working", "cards/new"), ("replaced", "cards/older")])
        self.assertEqual((before, moves), (self.store.for_sync()["feedback"], self.store.for_sync()["moves"]))
        plan["art"][0]["rounds"][1]["files"] = ["cards/old"]
        with self.assertRaises(Refused):
            self.store.review.tidy(plan, trial=False)
        self.assertEqual(len(self.topic("art", "The Card")["rounds"]), 2)


def jpeg(picture=b"picture"):
    """A made-up photo with the notes of a camera in it."""
    part = lambda kind, text: b"\xff" + bytes([kind]) + (len(text) + 2).to_bytes(2, "big") + text
    return (b"\xff\xd8" + part(0xE0, b"JFIF") + part(0xE1, b"Exif GPS 12.34 56.78") + part(0xDB, b"table") + part(0xFE, b"made by me")
            + part(0xDA, b"scan") + picture + b"\xff\xd9trailing GPS")


class NotesTest(TrackerTest):
    def note(self, number):
        return next(note for note in self.store.notes.all() if note["id"] == number)

    def add(self, text="Bigger hat\nwith a feather", key="key-12345678", **values):
        return self.store.notes.add(key, text, **values)

    def test_the_first_line_is_the_title_and_sending_twice_makes_one(self):
        number = self.add(area="Art")
        self.assertEqual(self.add("something else", area="Game"), number)
        self.assertEqual(len(self.store.notes.all()), 1)
        note = self.note(number)
        self.assertEqual((note["kind"], note["state"], note["title"], note["text"], note["area"], note["made_by"]),
                         ("idea", "open", "Bigger hat", "with a feather", "Art", "user"))
        long = self.note(self.add("word " * 100, key="a-long-one"))
        self.assertEqual((long["title"][-5:], long["text"]), ("word…", ("word " * 100).strip()))
        for text in ("", "  \n ", None, 5, "x" * 30_000):
            with self.assertRaises(Refused):
                self.add(text, key="another-key")

    def test_an_idea_becomes_a_task_and_everything_can_be_undone(self):
        number = self.add()
        notes = self.store.notes
        made_task = notes.change(number, {"kind": "task"})
        self.assertEqual((self.note(number)["state"], self.note(number)["text"]), ("todo", "with a feather"))
        done = notes.change(number, {"state": "done"})
        self.assertEqual((self.note(number)["finished_by"], self.note(number)["finished"] is not None), ("user", True))
        with self.assertRaises(Refused):
            notes.undo(made_task)  # Something newer happened
        notes.undo(done)
        self.assertEqual((self.note(number)["state"], self.note(number)["finished"]), ("todo", None))
        notes.undo(made_task)
        self.assertEqual(self.note(number)["kind"], "idea")
        with self.assertRaises(Refused):
            notes.undo(made_task)
        notes.change(number, {"state": "dropped"})
        self.assertEqual([(line["new"], line["changed"].get("state")) for line in notes.log(number)], [(False, "dropped"), (True, "open")])

    def test_wrong_changes_are_refused(self):
        number = self.add()
        for changes in ({"state": "done"}, {"kind": "poem"}, {"priority": "urgent"}, {"made_by": "me"}, {"key": "x"}, {"title": ""}, {"title": None},
                        {"milestone": number}, {"topic": 999}, {"photos": ["../tracker.db"]}, {"photos": ["0" * 32 + ".jpg"]}, "text"):
            with self.assertRaises(Refused, msg=changes):
                self.store.notes.change(number, changes)
        self.assertEqual(len(self.store.notes.log(number)), 1)

    def test_import_once_with_links(self):
        self.sync()
        plan = [{"key": "m1", "kind": "milestone", "title": "First level", "state": "next", "need": "your sprites"},
                {"key": "t1", "kind": "task", "title": "Draw the slime", "milestone": "m1", "topic": "art/Slime", "idea_of": "user", "source": "PLAN.md"}]
        self.assertEqual(len(self.store.notes.import_all(plan, trial=True)), 2)
        self.assertEqual(self.store.notes.all(), [])
        self.store.notes.import_all(plan, trial=False)
        self.assertEqual(self.store.notes.import_all(plan, trial=False), [])
        level, slime = self.store.notes.all()
        self.assertEqual((slime["milestone"], slime["topic"], slime["source"]), (level["id"], self.topic("art", "Slime")["id"], "PLAN.md"))
        with self.assertRaises(Refused):
            self.store.notes.import_all([{"key": "a", "kind": "idea", "title": "ok"}, {"key": "b", "kind": "task", "title": "x", "topic": "art/Nobody"}], trial=False)
        self.assertEqual(len(self.store.notes.all()), 2)
        self.sync()
        status = (self.game / "viewer/tracker-status.md").read_text()
        self.assertIn("## To do\n- Draw the slime", status)
        self.assertIn("- First level (needs: your sprites)", status)

    def test_photos_lose_their_notes_and_have_backups(self):
        name = self.store.notes.add_photo(jpeg())
        saved = (self.data / "photos" / name).read_bytes()
        self.assertIn(b"picture", saved)
        for private in (b"GPS", b"Exif", b"made by me"):
            self.assertNotIn(private, saved)
        for wrong in (b"", b"GIF89a", b"\xff\xd8\xff\xe1", b"\xff\xd8\xff\xe1\x00\x00" * 5, b"\xff\xd8<svg onload=x>", jpeg()[:-20]):
            with self.assertRaises(Refused, msg=wrong):
                self.store.notes.add_photo(wrong)
        number = self.add(photos=[name])
        self.store.backup()
        self.sync()
        copies = self.root / "state/backups"
        self.assertEqual((copies / "photos" / name).read_bytes(), saved)
        # The server is lost: the copy on the other computer brings back both
        new = Store(self.root / "new")
        new.restore(next(copies.glob("tracker-*.db")))
        self.assertEqual(new.notes.all()[0]["photos"], [name])
        self.assertEqual((self.root / "new/photos" / name).read_bytes(), saved)
        self.assertEqual(self.note(number)["photos"], [name])

    def test_notes_dont_touch_the_review_lists(self):
        self.sync()
        before = self.store.review.lists()
        self.add()
        self.assertIs(self.store.review.lists(), before)


class TimelineTest(TrackerTest):
    def line(self, kind, day=0, **wanted):
        """The line of a day that fits, or None."""
        days = self.store.timeline.days()["days"]
        return next((line for line in days[day]["lines"] if line["kind"] == kind and all(line.get(key) == value for key, value in wanted.items())), None)

    def test_one_line_per_topic_with_the_last_verdict(self):
        for name in ("idle", "hurt", "attack"):
            put(self.game / f"art/draft/enemies/troll_v1_{name}.png", name)
        self.sync()
        self.rate("art", "enemies/troll_v1_idle", "discard", comment="no")
        self.rate("art", "enemies/troll_v1_idle", "approved", comment="yes after all")
        self.rate_file("art", "enemies/troll_v1_hurt", "keep-working")
        undone = self.rate("art", "enemies/slime", "approved")
        self.store.review.undo(undone)
        line = self.line("review", title="Troll")
        self.assertEqual((line["verdicts"], line["comments"]), ([{"round": 1, "rating": "approved", "version": None, "others": 1}], 2))
        self.assertIsNone(self.line("review", title="Slime"))
        put(self.game / "art/draft/enemies/troll_v2_idle.png", "2")
        put(self.game / "art/draft/enemies/slime.png", "slime 2", OLD + 5)
        self.sync()
        self.assertEqual(self.line("review", title="Troll")["arrived"], 1)
        self.assertEqual(self.line("review", title="Slime")["changed"], 1)

    def test_tasks_and_ideas(self):
        notes = self.store.notes
        notes.import_all([{"key": "old", "kind": "task", "title": "From the old list"}], trial=False)
        self.assertEqual(self.store.timeline.days(), {"days": [], "more": None})
        task = notes.add("key-00000001", "Draw a hat", kind="task")
        notes.change(task, {"text": "a big one"})
        notes.change(task, {"state": "done"})
        notes.add("key-00000002", "An idea")
        turned = notes.add("key-00000003", "Another idea")
        notes.change(turned, {"kind": "task"})
        line = self.line("note", title="Draw a hat")
        self.assertEqual((line["state"], line["added"], line["who"]), ("done", True, "user"))
        self.assertEqual([idea["title"] for idea in self.line("idea")["ideas"]], ["An idea", "Another idea"])
        self.assertEqual(self.line("note", title="Another idea")["state"], "todo")
        self.assertIsNone(self.line("note", title="From the old list"))

    def test_days_end_at_midnight_and_come_in_pages(self):
        self.sync()
        midnight = time.mktime((2026, 3, 29, 0, 0, 0, 0, 0, -1))  # A day on which the clocks change
        with self.store.open() as db:
            for number, at in enumerate((midnight - 1, midnight, midnight + 80_000, *(midnight + 90_000 + 86_400 * day for day in range(20)))):
                db.execute("INSERT INTO entries (at, area, covers, rating) VALUES (?, 'art', ?, 'approved')", (at, json.dumps(["cat" if number % 2 else "enemies/slime"])))
        days, before = [], None
        while True:
            page = self.store.timeline.days(before)
            days += page["days"]
            before = page["more"]
            if before is None:
                break
        names = [day["day"] for day in days]
        self.assertEqual(names, sorted(set(names), reverse=True))
        self.assertEqual(names[-2:], ["2026-03-29", "2026-03-28"])
        self.assertEqual(len(days[-2]["lines"]), 2)

    def test_merges_and_direct_commits(self):
        def git(*arguments):
            subprocess.run(["git", "-C", self.game, "-c", "user.name=Me", "-c", "user.email=me@localhost", *arguments], check=True, capture_output=True)

        git("init", "-b", "main")
        git("commit", "--allow-empty", "-m", "Start")
        git("switch", "-c", "m1-map")
        for name in ("one", "two"):
            git("commit", "--allow-empty", "-m", name)
        git("switch", "main")
        git("merge", "--no-ff", "-m", "Merge m1-map: the big map", "m1-map")
        git("commit", "--allow-empty", "-m", "Small fix")
        with (self.root / "sync.toml").open("a") as file:
            file.write("code_history = true\n")
        self.sync()
        self.assertEqual((self.line("code", title="The big map")["commits"], self.line("code", title=None)["commits"]), (2, 2))
        git("commit", "--allow-empty", "-m", "Another")
        self.sync()
        self.assertEqual(self.line("code", title=None)["commits"], 3)


class StoreTest(TrackerTest):
    def test_used_files_and_wrong_versions_are_refused(self):
        self.sync()
        with self.assertRaises(Refused):
            self.rate("art", "cat", "discard")
        with self.assertRaises(Refused):
            self.rate("effects", "splash", "approved", version="C")
        self.rate("effects", "splash", "approved", version="B")
        self.sync()
        self.assertEqual(self.feedback("effects")["splash"]["version"], "B")

    def test_backup_can_be_restored(self):
        self.sync()
        self.comment("art", "cat", "first")
        backup = self.store.backup()
        self.comment("art", "cat", "second")
        before = self.store.restore(backup)
        self.assertEqual(self.part("art", "cat")["last"]["comment"], "first")
        self.store.restore(before)
        self.assertEqual(self.part("art", "cat")["last"]["comment"], "second")
        self.assertIsNotNone(self.store.log_in(PASSWORD))


class WebsiteTest(TrackerTest):
    def setUp(self):
        super().setUp()
        self.sync()
        settings = {"project": "Demo", "listen": "127.0.0.1", "port": 0, "low_space_gb": 0, "areas": ["Art"], "allow_this_computer": True,
                    "hosts": ["127.0.0.1"], "networks": ["127.0.0.0/8"]}
        self.server = TrackerServer(settings, self.store)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = None

    def ask(self, method, path, data=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(connection.close)
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        if self.cookie:
            headers["Cookie"] = self.cookie
        if data is not None:
            headers.setdefault("Content-Type", "application/json")
        connection.request(method, path, json.dumps(data) if data is not None else None, headers)
        response = connection.getresponse()
        return response.status, response.read(), response.headers

    def send_photo(self, data, kind="image/jpeg", **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/api/photo", data, {"Content-Type": kind, **({"Cookie": self.cookie} if self.cookie else {}), **headers})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_notes_and_photos_over_the_website(self):
        self.log_in()
        self.assertEqual(self.send_photo(jpeg(), kind="text/plain")[0], 415)
        self.assertEqual(self.send_photo(jpeg(), Origin="http://evil.example")[0], 403)
        self.assertEqual(self.send_photo(b"no photo")[0], 409)
        name = self.send_photo(jpeg(b"p" * 1_000_000))[1]["name"]
        note = {"key": "0123456789", "text": "Hello", "area": "Art", "photos": [name]}
        self.assertEqual(self.ask("POST", "/api/note", note)[0], 200)
        number = json.loads(self.ask("POST", "/api/note", note)[1])["id"]
        line = json.loads(self.ask("POST", "/api/note/change", {"number": number, "changes": {"kind": "task"}})[1])["id"]
        everything = json.loads(self.ask("GET", "/api/all")[1])
        self.assertEqual([(entry["title"], entry["kind"]) for entry in everything["notes"]], [("Hello", "task")])
        self.assertNotIn("key", everything["notes"][0])
        self.assertEqual(self.ask("POST", "/api/note/undo", {"number": line})[0], 200)
        self.assertEqual(self.ask("POST", "/api/note/change", {"number": number, "changes": {"made_by": "x"}})[0], 409)

    def log_in(self):
        status, _, headers = self.ask("POST", "/api/login", {"password": PASSWORD})
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly; SameSite=Strict", headers["Set-Cookie"])
        self.cookie = headers["Set-Cookie"].split(";")[0]

    def test_everything_needs_the_password(self):
        picture = self.item("art", "cat")["preview"]
        song = self.item("music", "theme")
        for path in ("/app.js", "/api/all", picture, song["small"], song["wave"], "/nothing"):
            self.assertEqual(self.ask("GET", path)[0], 401, path)
        self.assertIn(b'id="password"', self.ask("GET", "/")[1])
        for action in (*server.ACTIONS, *server.NOTE_ACTIONS):
            self.assertEqual(self.ask("POST", action, {})[0], 401, action)
        photo = self.store.notes.add_photo(jpeg())
        self.assertEqual(self.ask("GET", f"/photo/{photo}")[0], 401)
        self.assertEqual(self.ask("GET", "/api/note/log?number=1")[0], 401)
        self.assertEqual(self.send_photo(jpeg())[0], 401)
        self.log_in()
        self.assertEqual(self.ask("GET", f"/photo/{photo}")[0], 200)
        self.assertEqual(self.ask("GET", "/photo/../tracker.db")[0], 404)
        self.assertEqual(self.ask("GET", picture)[:2], (200, b"cat"))
        self.assertEqual(self.ask("GET", song["small"])[0], 200)
        self.store.set_password("another password")
        self.assertEqual(self.ask("GET", "/api/all")[0], 401)

    def test_guessing_is_stopped(self):
        for _ in range(5):
            self.assertEqual(self.ask("POST", "/api/login", {"password": "wrong"})[0], 403)
        self.assertEqual(self.ask("POST", "/api/login", {"password": PASSWORD})[0], 429)

    def test_other_websites_and_networks_are_refused(self):
        self.log_in()
        comment = {"number": self.part("art", "cat")["id"], "token": self.part("art", "cat")["token"], "comment": "evil"}
        self.assertEqual(self.ask("POST", "/api/say", comment, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/say", comment, Content_Type="text/plain")[0], 415)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.part("art", "cat")["last"]["comment"], "süß")
        self.server.settings["allow_this_computer"] = False
        with self.assertRaises((http.client.HTTPException, ConnectionError)):
            self.ask("GET", "/")
        self.assertFalse(self.server.verify_request(None, ("127.0.0.1", 1)))
        self.server.networks = [ipaddress.ip_network("192.0.2.0/24")]
        self.assertTrue(self.server.verify_request(None, ("192.0.2.7", 1)))
        self.server.settings["allow_this_computer"] = True
        with self.assertRaises((http.client.HTTPException, ConnectionError)):
            self.ask("GET", "/")

    def test_only_shown_folders_are_served(self):
        self.log_in()
        put(self.data / "files/story.md", "private")
        os.symlink(self.data / "files/story.md", self.data / "files/art/draft/link.png")
        for path in ("story.md", "art/draft/../../story.md", "art/draft/%2e%2e/%2e%2e/story.md", "art/draft/link.png",
                     "art/tools/make.py", "art/feedback.json", "../tracker.db", "/etc/hosts", "music/in-game/.gdignore"):
            self.assertEqual(self.ask("GET", f"/file/{path}")[0], 404, path)

    def test_old_pictures(self):
        put(self.game / "art/draft/enemies/slime.svg", "<svg>old</svg>")
        self.sync()
        self.log_in()
        self.rate("art", "enemies/slime", "keep-working", comment="rounder")
        self.sync()
        put(self.game / "art/draft/enemies/slime.svg", "<svg>new</svg>", OLD + 9)
        self.sync()
        topic = self.topic("art", "Slime")["id"]
        answer = json.loads(self.ask("GET", f"/api/history?topic={topic}")[1])
        self.assertGreater(answer["kept_since"], OLD)
        said = next(line for line in answer["rounds"][0]["lines"] if line["kind"] == "said")
        files = {file["file"]: file for file in said["pictures"][0]["files"]}
        self.assertEqual({name: file["shows"] for name, file in files.items()}, {"slime.aseprite": False, "slime.png": True, "slime.svg": True})
        address = files["slime.svg"]["address"]
        status, body, headers = self.ask("GET", address)
        self.assertEqual((status, body), (200, b"<svg>old</svg>"))
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        headers = self.ask("GET", address + "&download=1")[2]
        self.assertEqual(headers["Content-Disposition"], f"attachment; filename*=UTF-8''slime_{time.strftime('%Y-%m-%d')}.svg")
        number = address.split("?")[0]
        for wrong in ("?name=enemies/slime&file=../../feedback.json", "?name=../feedback&file=slime.svg", "?name=enemies/slime&file=", "", "?name=cat&file=cat.png"):
            self.assertEqual(self.ask("GET", number + wrong)[0], 404, wrong)
        self.assertEqual(self.ask("GET", "/old/99999?name=enemies/slime&file=slime.svg")[0], 404)
        # What he said before the tracker has no picture
        cat = json.loads(self.ask("GET", f"/api/history?topic={self.topic('art', 'Cat')['id']}")[1])
        self.assertEqual(cat["rounds"][0]["lines"][0]["pictures"], [])
        self.assertEqual(self.ask("GET", "/api/timeline?before=nonsense")[0], 200)
        self.cookie = None
        self.assertEqual(self.ask("GET", address)[0], 401)
        self.assertEqual(self.ask("GET", "/api/timeline")[0], 401)

    def test_parts_of_files(self):
        self.log_in()
        film = self.item("effects", "splash")["versions"][1]["address"]
        whole = bytes(range(200))
        for wanted, status, body in (("bytes=10-19", 206, whole[10:20]), ("bytes=190-", 206, whole[190:]), ("bytes=-5", 206, whole[-5:]),
                                     ("bytes=0-999", 206, whole), ("bytes=200-", 416, b""), ("nonsense", 200, whole)):
            self.assertEqual(self.ask("GET", film, Range=wanted)[:2], (status, body), wanted)
        self.assertEqual(self.ask("GET", film.split("?")[0] + "?v=1-1")[0], 404)

    def test_unchanged_lists_are_not_sent_again(self):
        self.log_in()
        tag = self.ask("GET", "/api/all")[2]["ETag"]
        self.assertEqual(self.ask("GET", "/api/all", If_None_Match=tag)[:2], (304, b""))
        self.assertEqual(self.ask("POST", "/api/say", {
            "number": self.part("art", "cat")["id"], "token": self.part("art", "cat")["token"], "comment": "new"})[0], 200)
        self.assertEqual(self.ask("GET", "/api/all", If_None_Match=tag)[0], 200)

    def test_low_space_is_shown(self):
        self.log_in()
        self.assertIsNone(json.loads(self.ask("GET", "/api/all")[1])["low_space"])
        self.server.settings["low_space_gb"] = 10**9
        self.assertGreater(json.loads(self.ask("GET", "/api/all")[1])["low_space"], 0)


if __name__ == "__main__":
    unittest.main()
