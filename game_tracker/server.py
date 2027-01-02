"""The website of the tracker. Everything except the login page needs the password."""

import gzip
import hashlib
import ipaddress
import json
import mimetypes
import re
import shutil
import socket
import sys
import threading
import time
import traceback
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from game_tracker import agents
from game_tracker import library
from game_tracker.marks import LARGEST_PICTURE, LARGEST_SOUND
from game_tracker.notes import LONGEST_PHOTO, PHOTO_NAME
from game_tracker.review import Refused
from game_tracker.store import SESSION_DAYS

WEB = Path(__file__).resolve().parent.parent / "web"
# What the pages consist of: address -> (file, type)
OPEN_PAGE = {
    "/login": ("login.html", "text/html"),
    "/login.js": ("login.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
PAGE = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/errors.js": ("errors.js", "text/javascript"),
    "/icons.js": ("icons.js", "text/javascript"),
    "/rows.js": ("rows.js", "text/javascript"),
    "/library.js": ("library.js", "text/javascript"),
    "/topic.js": ("topic.js", "text/javascript"),
    "/picture.js": ("picture.js", "text/javascript"),
    "/filmtime.js": ("filmtime.js", "text/javascript"),
    "/swipe.js": ("swipe.js", "text/javascript"),
    "/zoom.js": ("zoom.js", "text/javascript"),
    "/gif.js": ("gif.js", "text/javascript"),
    "/marks.js": ("marks.js", "text/javascript"),
    "/large.js": ("large.js", "text/javascript"),
    "/check.js": ("check.js", "text/javascript"),
    "/part.js": ("part.js", "text/javascript"),
    "/sound.js": ("sound.js", "text/javascript"),
    "/player.js": ("player.js", "text/javascript"),
    "/film.js": ("film.js", "text/javascript"),
    "/dialogs.js": ("dialogs.js", "text/javascript"),
    "/notes.js": ("notes.js", "text/javascript"),
    "/outbox.js": ("outbox.js", "text/javascript"),
    "/home.js": ("home.js", "text/javascript"),
}
# What the page can do: address -> (method of Review, Notes or Marks, needed values, optional values)
ACTIONS = {
    "/api/say": ("say", ("number", "token"), ("rating", "comment", "name", "folder", "version", "marks")),
    "/api/undo": ("undo", ("number",), ()),
    "/api/draft": ("save_draft", ("number", "name", "text"), ()),
    "/api/state": ("set_state", ("number", "state"), ()),
    "/api/rename": ("rename", ("topic", "name"), ()),
    "/api/main": ("set_main", ("number", "name"), ()),
    "/api/alone": ("leave_alone", ("numbers",), ()),
    "/api/join": ("join", ("numbers",), ("topic", "name")),
    "/api/split": ("split", ("number", "names", "name"), ()),
}
MARK_ACTIONS = {
    "/api/mark": ("save", ("key", "name", "version", "file", "width", "height", "frame", "frames", "points", "words", "number"), ("area",)),
    "/api/mark/remove": ("remove", ("key",), ()),
    "/api/mark/judge": ("judge", ("mark", "verdict"), ("words", "name", "version", "frame")),
    "/api/mark/undo": ("undo", ("number",), ()),
    "/api/mark/pictures": ("add_pictures", ("key",), ("spot", "whole", "sound")),
}
NOTE_ACTIONS = {
    "/api/note": ("add", ("key", "text"), ("kind", "area", "priority", "topic", "photos")),
    "/api/note/change": ("change", ("number", "changes"), ()),
    "/api/note/undo": ("undo", ("number",), ()),
}
CLOSING_ACTIONS = {
    "/api/link": ("link", ("note",), ("rounds", "marks")),
    "/api/unlink": ("unlink", ("note", "kind", "target"), ()),
    "/api/note/reopen": ("reopen", ("number",), ()),
}
PAGE_POLICY = "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
# A picture can contain code (SVG). Opened on its own it must not be able to do anything.
FILE_POLICY = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; sandbox"
LONGEST_REQUEST = 200_000
CHUNK = 256 * 1024
TRIES = 5
LOCKED_SECONDS = 15 * 60
SHOWN_ROOTS = [f"{library.ROOTS[area]}/{folder}" for area, folders in library.SHOWN.items() for folder in folders]


# The colours a theme can change. What they are for stands in web/style.css
COLOURS = ("page", "panel", "card", "hover", "soft", "line", "rule", "quiet", "text", "dim", "main", "main-hover", "on-main", "chosen", "on-chosen",
           "wait", "need", "good", "again", "no", "mark", "on-mark", "checks-1", "checks-2", "error")


def theme_css(theme):
    """The [theme] of the settings as CSS. Only known names with plain colours get into the page. One mistake, and the neutral colours stay."""
    if not theme:
        return ""
    if not isinstance(theme, dict) or not all(name in COLOURS and isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) for name, value in theme.items()):
        print(f"The theme in the settings is not used: it may only have these names, each with a colour like #1a2b3c: {', '.join(COLOURS)}", file=sys.stderr, flush=True)
        return ""
    return ":root { " + " ".join(f"--{name}: {value};" for name, value in theme.items()) + " }\n"


def name_colours(project, parts):
    """The name of the project in parts, each with one of COLOURS. One mistake, and the whole name has the colour of the text."""
    if not parts:
        return [[project, "text"]]
    if not isinstance(parts, list) or not all(isinstance(part, list) and len(part) == 2 and isinstance(part[0], str) and part[1] in COLOURS for part in parts) \
            or "".join(part[0] for part in parts) != project:
        print(f"name_colours in the settings is not used: its parts must give the name of the project together, each with one of {', '.join(COLOURS)}", file=sys.stderr, flush=True)
        return [[project, "text"]]
    return parts


def is_own_address(address):
    """Only an address of this computer can be used to open a socket here."""
    with socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET) as probe:
        try:
            probe.bind((address, 0))
        except OSError:
            return False
        return True


def encode(body):
    """As JSON, without what only the server needs (the key "_")."""
    def visible(value):
        if isinstance(value, dict):
            return {key: visible(part) for key, part in value.items() if key != "_"}
        return [visible(part) for part in value] if isinstance(value, list) else value
    return json.dumps(visible(body), ensure_ascii=False).encode()


class TrackerServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, settings, store):
        self.settings = settings
        self.store = store
        self.networks = [ipaddress.ip_network(network) for network in settings["networks"]]
        self.theme = theme_css(settings.get("theme")).encode()
        self.name_colours = name_colours(settings["project"], settings.get("name_colours"))
        self.failures = {}  # address -> times of wrong passwords
        self.failures_lock = threading.Lock()
        super().__init__((settings["listen"], settings["port"]), Handler)

    def verify_request(self, request, client_address):
        """A second safety net behind the firewall. This computer itself gets no answer under any of its
        addresses, because that is where a public tunnel would come from."""
        address = client_address[0]
        if not any(ipaddress.ip_address(address) in network for network in self.networks):
            return False
        return self.settings["allow_this_computer"] or not is_own_address(address)

    def tries_left(self, address):
        with self.failures_lock:
            limit = time.time() - LOCKED_SECONDS
            for known in list(self.failures):
                self.failures[known] = [at for at in self.failures[known] if at > limit]
                if not self.failures[known]:
                    del self.failures[known]
            return TRIES - len(self.failures.get(address, ()))

    def count_failure(self, address):
        with self.failures_lock:
            self.failures.setdefault(address, []).append(time.time())

    def low_space(self):
        """Free gigabytes if a disk is getting full, else None."""
        free = min(shutil.disk_usage(path).free for path in ("/", self.store.data)) / 1e9
        return round(free, 1) if free < self.settings["low_space_gb"] else None

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), (ConnectionError, TimeoutError)):
            traceback.print_exc()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "tracker"
    sys_version = ""
    timeout = 60

    def do_GET(self):
        self.guarded(self.get)

    def do_POST(self):
        self.guarded(self.post)

    def guarded(self, action):
        try:
            # Protects against websites that pretend to be this one
            if urlsplit(f"//{self.headers.get('Host', '')}").hostname not in self.server.settings["hosts"]:
                self.refuse(403, "Unknown address. Add it to hosts in the settings.")
                return
            action()
        except Refused as problem:
            self.reply_json(409, {"error": str(problem)})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self.refuse(500, "Something went wrong in the tracker.")

    def logged_in(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("session")
        except CookieError:
            return False
        return cookie is not None and self.server.store.is_logged_in(cookie.value)

    def get(self):
        address = urlsplit(self.path)
        path = unquote(address.path)
        if path in OPEN_PAGE:
            self.send_page(*OPEN_PAGE[path])
        elif path == "/theme.css":
            self.reply_cached(self.server.theme, "text/css; charset=utf-8")
        elif not self.logged_in():
            if path == "/":
                self.send_page(*OPEN_PAGE["/login"])
            else:
                self.reply_json(401, {"error": "Please log in again."})
        elif path in PAGE:
            self.send_page(*PAGE[path])
        elif path == "/api/all":
            store = self.server.store
            body = {"project": self.server.settings["project"], "name_colours": self.server.name_colours, "lists": store.review.lists(), "drafts": store.review.drafts(),
                    "marks": store.marks.for_page(), "open_marks": store.marks.open_for_page(), "notes": store.notes.all(), "belongs": store.closing.for_page(), "areas": self.server.settings["areas"],
                    "sessions": store.timeline.newest_session(),
                    "low_space": self.server.low_space(), **store.status()}
            self.reply_cached(encode(body), "application/json")
        elif path == "/api/timeline":
            before = parse_qs(address.query).get("before", [""])[0]
            days = self.server.store.timeline.days(before if re.fullmatch(r"\d{4}-\d\d-\d\d", before) else None)
            self.reply_cached(json.dumps(days, ensure_ascii=False).encode(), "application/json")
        elif path == "/api/brief":
            text = agents.Agents(self.server.store, self.server.settings).text(time.time() - agents.FIRST_DAYS * 86400, f"the last {agents.FIRST_DAYS} days")
            self.reply_json(200, {"text": text})
        elif re.fullmatch(r"/old/\d{1,15}", path):
            self.send_old(int(path.removeprefix("/old/")), parse_qs(address.query))
        elif path == "/api/note/log":
            number = parse_qs(address.query).get("number", [""])[0]
            self.reply_json(200, self.server.store.notes.log(int(number) if number.isdecimal() else 0))
        elif path.startswith("/photo/") and PHOTO_NAME.fullmatch(path.removeprefix("/photo/")):
            self.send_file(self.server.store.notes.photos / path.removeprefix("/photo/"), None, True)
        elif re.fullmatch(r"/mark/[0-9a-f]{32}\.(png|wav)", path):
            self.send_file(self.server.store.marks.folder / path.removeprefix("/mark/"), None, True)
        elif path == "/api/history":
            self.reply_json(200, self.server.store.review.history(parse_qs(address.query).get("topic", [""])[0]))
        elif path.startswith("/file/"):
            self.send_shown(path.removeprefix("/file/"), parse_qs(address.query).get("v", [None])[0])
        elif re.fullmatch(r"/small/[0-9a-f]{20}\.(ogg|json)", path):
            self.send_file(self.server.store.small / path.removeprefix("/small/"), None, True)
        else:
            self.reply_json(404, {"error": "Not found"})

    def post(self):
        # Other websites can't send JSON here without permission, so these
        # checks stop them from rating anything.
        origin = self.headers.get("Origin")
        photo = self.path == "/api/photo"
        if self.headers.get("Content-Type") != ("image/jpeg" if photo else "application/json"):
            self.refuse(415, "JSON only")
            return
        if origin and urlsplit(origin).netloc != self.headers["Host"]:
            self.refuse(403, "Requests from other websites aren't allowed.")
            return
        largest = LONGEST_PHOTO if photo else 2 * (LARGEST_PICTURE + LARGEST_SOUND) if self.path == "/api/mark/pictures" else LONGEST_REQUEST  # As text
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or int(length) > (largest if self.logged_in() else LONGEST_REQUEST):
            self.refuse(413, "This text is too long.")
            return
        body = self.rfile.read(int(length))
        if self.path != "/api/login" and not self.logged_in():
            self.reply_json(401, {"error": "Please log in again."})
            return
        store = self.server.store
        if photo:
            self.reply_json(200, {"name": store.notes.add_photo(body)})
            return
        try:
            data = json.loads(body)
            if self.path == "/api/login":
                self.log_in(data["password"])
                return
            if self.path in ACTIONS:
                place, (name, needed, optional) = store.review, ACTIONS[self.path]
            elif self.path in NOTE_ACTIONS:
                place, (name, needed, optional) = store.notes, NOTE_ACTIONS[self.path]
            elif self.path in MARK_ACTIONS:
                place, (name, needed, optional) = store.marks, MARK_ACTIONS[self.path]
            elif self.path in CLOSING_ACTIONS:
                place, (name, needed, optional) = store.closing, CLOSING_ACTIONS[self.path]
            else:
                self.reply_json(404, {"error": "Not found"})
                return
            values = {key: data[key] for key in needed} | {key: data[key] for key in optional if key in data}
            # A note that waited on a phone can still have the old name of an area
            renamed = self.server.settings["old_areas"]
            for place_of_area in (values, values.get("changes")):
                if self.path in NOTE_ACTIONS and isinstance(place_of_area, dict) and isinstance(place_of_area.get("area"), str):
                    place_of_area["area"] = renamed.get(place_of_area["area"], place_of_area["area"])
        except (ValueError, KeyError, TypeError):
            self.reply_json(400, {"error": "This request is incomplete."})
            return
        self.reply_json(200, {"id": getattr(place, name)(**values)})

    def log_in(self, password):
        address = self.client_address[0]
        if self.server.tries_left(address) <= 0:
            self.reply_json(429, {"error": "Too many wrong passwords. Try again in 15 minutes."})
            return
        # Counted before checking, so many tries at once don't get around the limit
        self.server.count_failure(address)
        token = self.server.store.log_in(password) if isinstance(password, str) else None
        if token is None:
            self.reply_json(403, {"error": "Wrong password."})
            return
        with self.server.failures_lock:
            self.server.failures.pop(address, None)
        cookie = f"session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_DAYS * 86400}"
        self.reply(200, b"{}", "application/json", {"Set-Cookie": cookie})

    def send_page(self, file, kind):
        self.reply_cached((WEB / file).read_bytes(), f"{kind}; charset=utf-8")

    def send_shown(self, relative, version):
        files = self.server.store.files
        file = (files / relative).resolve()
        allowed = any(file.is_relative_to(files.resolve() / root) for root in SHOWN_ROOTS)
        if not allowed or any(part.startswith(".") for part in Path(relative).parts):
            self.reply_json(404, {"error": "Not found"})
            return
        self.send_file(file, version, version is not None)

    def send_old(self, number, query):
        name, file = (query.get(key, [""])[0] for key in ("name", "file"))
        found = self.server.store.review.old_file(number, name, file)
        if found is None:
            self.reply_json(404, {"error": "This old version wasn't kept."})
            return
        content, download = found
        headers = {"Cache-Control": "private, max-age=31536000, immutable"}
        if "download" in query:
            # Saved, never opened: a picture can contain code (SVG)
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(download, safe='')}"
        self.reply(200, content, mimetypes.guess_type(file)[0] or "application/octet-stream", headers, FILE_POLICY)

    def send_file(self, file, version, keep):
        try:
            source = file.open("rb")
        except OSError:
            self.reply_json(404, {"error": "Not found"})
            return
        with source:
            # A file that was replaced meanwhile is never shown as the version the page asked for.
            if version is not None and version != library.signature(file):
                self.reply_json(404, {"error": "This version was replaced"})
                return
            size = source.seek(0, 2)
            start, end, status = 0, size - 1, 200
            wanted = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if wanted and any(wanted.groups()):
                first, last = wanted.groups()
                start = int(first) if first else max(0, size - int(last))
                end = min(int(last), size - 1) if first and last else size - 1
                if start > end:
                    self.reply(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                    return
                status = 206
            self.send_response(status)
            self.send_header("Content-Type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            # An address with a version always means the same file, so the phone may keep it.
            self.send_header("Cache-Control", "private, max-age=31536000, immutable" if keep else "no-store")
            self.safety_headers(FILE_POLICY)
            self.end_headers()
            source.seek(start)
            left = end - start + 1
            while left and (chunk := source.read(min(CHUNK, left))):
                self.wfile.write(chunk)
                left -= len(chunk)
            if left:
                self.close_connection = True

    def reply_cached(self, body, kind):
        """The browser asks again every time, but only gets the content if it changed."""
        tag = f'"{hashlib.sha256(body).hexdigest()[:20]}"'
        headers = {"ETag": tag, "Cache-Control": "private, no-cache", "Vary": "Cookie, Accept-Encoding"}
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            return
        if "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 5)
            headers["Content-Encoding"] = "gzip"
        self.reply(200, body, kind, headers)

    def refuse(self, status, text):
        # The rest of the request wasn't read, so this connection can't be used again.
        self.close_connection = True
        self.reply_json(status, {"error": text}, {"Connection": "close"})

    def reply_json(self, status, data, headers=None):
        self.reply(status, json.dumps(data).encode(), "application/json", headers)

    def reply(self, status, body, kind, headers=None, policy=PAGE_POLICY):
        headers = {"Cache-Control": "no-store", **(headers or {})}
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.safety_headers(policy)
        self.end_headers()
        self.wfile.write(body)

    def safety_headers(self, policy):
        self.send_header("Content-Security-Policy", policy)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def log_message(self, *args):
        pass
