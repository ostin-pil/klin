"""The asset desk: a local web app over the store, for review and history.

    klin desk [--project NAME] [--port 8765] [--theme theme.css] [--open]

It serves one page, `desk.html`, and a small JSON API over the store's
records. Reading is free; every write goes through the store, so a verdict or
a queue mark is appended and committed exactly as `klin.store` promises, and
the page can never edit history.

Three screens: a grid of assets with a filter row, an asset's candidates side
by side with one key per verdict, and the asset's history.

The server binds to 127.0.0.1 only. A write must carry the per-run token the
page was served with and a `Host` of this machine, so another site open in the
same browser cannot post verdicts to it.

`--theme` names a CSS file served after the desk's own. The desk's look is a
set of `--desk-*` custom properties, and a project's theme sets them, so the
desk can wear a project's design system without klin knowing it.
"""

import json
import mimetypes
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import store as store_mod

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "desk.html")
MAGIC = (
    (b"\x89PNG", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"glTF", "model/gltf-binary"),
    (b"RIFF", "image/webp"),
)


def kind_of(path, name=None):
    """A blob's content type, by its magic bytes, then by the name a record gives it."""
    with open(path, "rb") as handle:
        head = handle.read(8)
    for magic, kind in MAGIC:
        if head.startswith(magic):
            return kind
    if name:
        guess = mimetypes.guess_type(name)[0]
        if guess:
            return guess
    if head[:1] in (b"{", b"["):
        return "application/json"
    return "application/octet-stream"


class Desk(object):
    """What the handler needs: the store, the token, and the theme."""

    def __init__(self, st, project=None, theme=None):
        self.st = st
        self.project = project
        self.theme = theme
        self.token = secrets.token_urlsafe(24)

    def assets(self):
        out = []
        for path, record in self.st.records():
            folder = os.path.relpath(os.path.dirname(path), self.st.root).replace(os.sep, "/")
            if isinstance(record, store_mod.StoreError):
                out.append({"folder": folder, "error": str(record)})
                continue
            out.append(dict(record, folder=folder, notes_now=store_mod.notes_now(record)))
        out.sort(key=lambda r: r["folder"])
        return out

    def shaped(self, folder):
        """One record as the page reads it: its folder and its notes as they are now."""
        record = self.st.read(folder)
        return dict(record, folder=folder, notes_now=store_mod.notes_now(record))

    def history(self, folder):
        """The record's commits, newest first: hash, date, subject."""
        rel = os.path.relpath(self.st.record_path(folder), self.st.root).replace(os.sep, "/")
        _, out = self.st._git("log", "--format=%H%x09%cI%x09%s", "--", rel)
        rows = []
        for line in out.splitlines():
            parts = line.split("\t", 2)
            if len(parts) == 3:
                rows.append({"commit": parts[0], "date": parts[1], "subject": parts[2]})
        return rows

    def page(self):
        html = open(PAGE, encoding="utf-8").read()
        boot = {"token": self.token, "project": self.project, "root": self.st.root,
                "theme": bool(self.theme)}
        return html.replace("/*BOOT*/{}", json.dumps(boot))


def make_handler(desk):
    class Handler(BaseHTTPRequestHandler):
        server_version = "klin-desk"

        def log_message(self, fmt, *args):  # quiet: the terminal is the owner's
            pass

        def _send(self, code, body, kind="application/json", cache=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            elif isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith(("text/", "application/json")) else ""))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if cache:
                self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def _local(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in ("127.0.0.1", "localhost", "::1")

        def do_GET(self):
            if not self._local():
                return self._send(403, {"error": "the desk answers this machine only"})
            url = urlparse(self.path)
            query = parse_qs(url.query)
            try:
                if url.path == "/":
                    return self._send(200, desk.page(), "text/html")
                if url.path == "/theme.css":
                    if not desk.theme:
                        return self._send(200, "", "text/css")
                    return self._send(200, open(desk.theme, encoding="utf-8").read(), "text/css")
                if url.path == "/api/assets":
                    return self._send(200, desk.assets())
                if url.path == "/api/history":
                    return self._send(200, desk.history(query.get("folder", [""])[0]))
                if url.path.startswith("/blob/"):
                    sha = url.path[len("/blob/"):]
                    path = desk.st.blob_path(sha)
                    if not os.path.isfile(path):
                        return self._send(404, {"error": "no blob %s" % sha})
                    data = open(path, "rb").read()
                    kind = kind_of(path, query.get("name", [None])[0])
                    return self._send(200, data, kind, "private, max-age=31536000, immutable")
            except store_mod.StoreError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(404, {"error": "no such page"})

        def do_POST(self):
            if not self._local():
                return self._send(403, {"error": "the desk answers this machine only"})
            if not secrets.compare_digest(self.headers.get("X-Klin-Token", ""), desk.token):
                return self._send(403, {"error": "this page is not the desk's; reload it"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._send(400, {"error": "the body is not JSON"})
            url = urlparse(self.path)
            try:
                folder = body.get("folder") or ""
                if url.path == "/api/verdict":
                    desk.st.append_verdict(folder, body.get("candidate"), body.get("verdict"),
                                           note=(body.get("note") or "").strip() or None)
                elif url.path == "/api/note":
                    desk.st.append_note(folder, text=body.get("text"), candidate=body.get("candidate"),
                                        supersedes=body.get("supersedes"), delete=bool(body.get("delete")))
                elif url.path == "/api/queue":
                    desk.st.append_queue(folder, body.get("mark"), candidate=body.get("candidate"))
                else:
                    return self._send(404, {"error": "no such action"})
                return self._send(200, desk.shaped(folder))
            except store_mod.StoreError as exc:
                return self._send(400, {"error": str(exc)})

    return Handler


def serve(desk, port=8765, open_browser=False, ready=None):
    """Serve until interrupted. `ready`, if given, is called with the server."""
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(desk))
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    if ready:
        ready(server, url)
    if open_browser:
        threading.Timer(0.3, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return url
