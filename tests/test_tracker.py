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
import unittest
import unittest.mock
import wave
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

import connection  # noqa: E402
import library  # noqa: E402
import receive  # noqa: E402
from server import TrackerServer  # noqa: E402
from store import Refused, Store  # noqa: E402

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

    def item(self, area, name):
        return next((item for item in self.store.lists()[area] if item["name"] == name), None)

    def rate(self, area, name, rating, **more):
        item = self.item(area, name)
        self.store.rate(area, item["folder"], name, rating, **{"state": item["state"], **more})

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
        self.assertEqual(self.item("art", "cat")["comment"], "süß")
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
        state = self.item("art", "enemies/slime")["state"]
        put(self.game / "art/draft/enemies/slime.png", "slime 2", OLD + 1000)
        self.sync()
        with self.assertRaises(Refused):
            self.rate("art", "enemies/slime", "approved", state=state)

    def test_a_move_never_replaces_a_file(self):
        self.sync()
        self.rate("art", "enemies/slime", "approved")
        put(self.game / "art/finished-potential/enemies/slime.png", "another slime")
        self.sync()
        self.assertEqual((self.game / "art/draft/enemies/slime.png").read_text(), "slime 1")
        self.assertEqual((self.game / "art/finished-potential/enemies/slime.png").read_text(), "another slime")
        self.assertIn("already has slime.png", next(
            item["moving"] for item in self.store.lists()["art"] if item["name"] == "enemies/slime" and "moving" in item))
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
        self.assertEqual([path.read_bytes()[:6] for path in (self.root / "state/backups").iterdir()], [b"SQLite"])

    def test_the_status_file_tells_what_was_said(self):
        self.sync()
        status = self.game / "viewer/tracker-status.md"
        art = status.read_text().split("## Art:")[1].split("\n## ")[0]
        self.assertIn("- enemies/slime", art.splitlines())
        self.store.comment("art", "enemies/slime", "Too flat.\nMore shine.")
        self.rate("art", "enemies/slime", "keep-working")
        self.rate("effects", "splash", "approved", version="B")
        self.sync()
        text = status.read_text()
        art = text.split("## Art:")[1].split("\n## ")[0]
        self.assertNotIn("- enemies/slime", art.splitlines())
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
        self.store.comment("art", "cat", "first")
        backup = self.store.backup()
        self.store.comment("art", "cat", "second")
        before = self.store.restore(backup)
        self.assertEqual(self.item("art", "cat")["comment"], "first")
        self.store.restore(before)
        self.assertEqual(self.item("art", "cat")["comment"], "second")
        self.assertIsNotNone(self.store.log_in(PASSWORD))


class WebsiteTest(TrackerTest):
    def setUp(self):
        super().setUp()
        self.sync()
        settings = {"project": "Demo", "listen": "127.0.0.1", "port": 0, "low_space_gb": 0, "allow_this_computer": True,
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
        self.assertEqual(self.ask("POST", "/api/comment", {"area": "art", "name": "cat", "comment": "x"})[0], 401)
        self.log_in()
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
        comment = {"area": "art", "name": "cat", "comment": "evil"}
        self.assertEqual(self.ask("POST", "/api/comment", comment, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/comment", comment, Content_Type="text/plain")[0], 415)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.item("art", "cat")["comment"], "süß")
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
        self.assertEqual(self.ask("POST", "/api/comment", {"area": "art", "name": "cat", "comment": "new"})[0], 200)
        self.assertEqual(self.ask("GET", "/api/all", If_None_Match=tag)[0], 200)

    def test_low_space_is_shown(self):
        self.log_in()
        self.assertIsNone(json.loads(self.ask("GET", "/api/all")[1])["low_space"])
        self.server.settings["low_space_gb"] = 10**9
        self.assertGreater(json.loads(self.ask("GET", "/api/all")[1])["low_space"], 0)


if __name__ == "__main__":
    unittest.main()
