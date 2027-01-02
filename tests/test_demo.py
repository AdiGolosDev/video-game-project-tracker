"""The demo has no login, so these tests watch that only this computer gets in.

Run: python3 -m unittest tests.test_demo
"""

import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import demo  # noqa: E402
from game_tracker import agents, library  # noqa: E402
import tracker  # noqa: E402
from game_tracker.store import Store  # noqa: E402


class DemoTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve() / "demo"
        self.settings = tracker.load_settings(demo.prepare(self.folder))
        self.store = Store(self.settings["data"])
        self.done = demo.take_in(self.store, None)

    def serve(self, **settings):
        server = demo.DemoServer({**self.settings, "port": 0, **settings}, self.store)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server

    def ask(self, server, method="GET", path="/api/all", body=None, host=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.putrequest(method, path, skip_host=True)
        connection.putheader("Host", host or f"127.0.0.1:{server.server_port}")
        for name, value in headers.items():
            connection.putheader(name.replace("_", "-"), value)
        if body is not None:
            connection.putheader("Content-Length", str(len(body)))
        connection.endheaders(body)
        answer = connection.getresponse()
        return answer.status, answer.read()

    def test_only_this_computer(self):
        server = self.serve(listen="0.0.0.0", networks=["0.0.0.0/0"], hosts=["evil.example"])  # Whatever the settings say
        self.assertEqual(server.server_address[0], "127.0.0.1")
        self.assertEqual(self.ask(server)[0], 200)
        self.assertEqual(self.ask(server, host=f"localhost:{server.server_port}")[0], 200)
        for host in ("evil.example", f"evil.example:{server.server_port}", "127.0.0.1", "localhost:1", f"0.0.0.0:{server.server_port}"):
            with self.subTest(host):
                self.assertEqual(self.ask(server, host=host)[0], 403)

    def test_passed_on_requests(self):
        server = self.serve()
        for name in ("X_Forwarded_For", "x_forwarded_proto", "Forwarded", "Via", "CF_Connecting_IP", "X_Real_IP", "Tailscale_User_Login"):
            with self.subTest(name):
                self.assertEqual(self.ask(server, **{name: "192.0.2.1"})[0], 403)

    def test_other_websites_cannot_write(self):
        before = len(self.store.notes.all())
        server, body = self.serve(), json.dumps({"key": "0" * 32, "text": "hello"}).encode()
        for origin in ("http://evil.example", "null"):
            self.assertEqual(self.ask(server, "POST", "/api/note", body, Origin=origin, Content_Type="application/json")[0], 403)
        self.assertEqual(len(self.store.notes.all()), before)

    def test_folder(self):
        kept = self.folder / "files/art/draft/creatures/mine.png"
        kept.write_bytes(b"mine")
        demo.prepare(self.folder)
        self.assertEqual(kept.read_bytes(), b"mine")  # Used again, not made again
        for name in ("game.txt", "settings.toml"):  # Somebody's own folder, or a real tracker
            other = self.folder.parent / name.replace(".", "-")
            other.mkdir()
            (other / name).write_text('project = "My game"\n')
            with self.subTest(name), self.assertRaises(SystemExit):
                demo.prepare(other)
            self.assertEqual([file.name for file in other.iterdir()], [name])

    def test_approve_and_new_round(self):
        art = self.folder / "files/art"
        for name in ("slime_v4", "dragon_v4"):
            (art / f"draft/creatures/{name}.png").write_bytes((art / "draft/creatures/dragon_v1.png").read_bytes())
        done = demo.take_in(self.store, self.done)
        part = next(part for topic in self.store.review.lists()["art"] for part in topic["rounds"] if part["pieces"][0]["name"] == "creatures/slime_v4")
        self.store.review.say(part["id"], part["token"], rating="approved")
        demo.take_in(self.store, done)
        self.assertTrue((art / library.POTENTIAL / "creatures/slime_v4.png").exists())
        self.assertFalse((art / "draft/creatures/slime_v4.png").exists())
        dragon = next(topic for topic in self.store.review.lists()["art"] if topic["name"] == "Dragon")
        self.assertEqual(sorted(part["number"] for part in dragon["rounds"]), [1, 2, 3, 4])

    def test_the_story(self):
        """Every verdict still belongs to its file, every mark has its pictures, and it all happened just now."""
        lists = self.store.review.lists()
        states = {item["name"]: item["rating"] for area in lists.values() for topic in area for part in topic["rounds"] for item in part["pieces"]}
        self.assertEqual(states["dragon_fury_v2"], "approved")
        self.assertEqual(states["creatures/slime_v1"], "keep-working")
        self.assertEqual(states["creatures/dragon_v3"], "approved")
        self.assertIsNone(states["slime_landing_v3"], "The visitor decides about it")
        self.assertFalse([item["name"] for area in lists.values() for topic in area for part in topic["rounds"] for item in part["pieces"] if item["changed_since_rating"]])
        with self.store.open() as db:
            marks = db.execute("SELECT * FROM marks").fetchall()
            self.assertLess(abs(time.time() - db.execute("SELECT MAX(at) FROM round_notes").fetchone()[0]), 60)
        self.assertGreaterEqual(len(marks), 8)
        for mark in marks:
            self.assertTrue((self.store.marks.folder / f"{mark['spot']}.png").exists(), mark["words"])
        brief = agents.Agents(self.store, self.settings).run(["brief", "--role", "art"])
        self.assertIn("approved", brief)

    def test_songs_have_a_waveform(self):
        for song in self.store.review.lists()["music"]:
            self.assertTrue(song["rounds"][0]["pieces"][0]["wave"], "The page can draw it without loading it")


if __name__ == "__main__":
    unittest.main()
