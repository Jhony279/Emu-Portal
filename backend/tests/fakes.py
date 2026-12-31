"""Stand-ins for the Docker API (over HTTP, as the real SDK sees it) and for Selkies."""

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app.consoles import console_of
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response


class FakeDocker:
    def __init__(self, users_dir: Path):
        self.users_dir = users_dir
        self.containers: dict[str, dict] = {}
        self.calls: list[str] = []
        self.creates: list[dict] = []
        self.has_image = True
        self.fail_start = False
        self.taken_ports: set[str] = set()  # by other programs
        self.self_mounts: list[dict] | None = None
        self.clean_exit = True
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def reply(self, status, body=None):
                data = b"" if body is None else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def handle_any(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"null") if length else None
                url = urlsplit(self.path)
                path = re.sub(r"^/v[\d.]+", "", url.path)
                fake.route(self, self.command, path, parse_qs(url.query), body)

            do_GET = do_POST = do_DELETE = do_HEAD = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"tcp://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def add(self, name, labels, status="running"):
        self.containers[name] = {
            "Id": name,
            "Name": "/" + name,
            "Config": {"Labels": labels, "Image": "melonds"},
            "Image": "sha256:1",
            "State": {"Status": status},
        }

    def find(self, ref):
        return self.containers.get(ref)

    def route(self, h, method, path, query, body):
        self.calls.append(f"{method} {path}")
        if path == "/version":
            return h.reply(200, {"ApiVersion": "1.47", "Version": "27"})
        if path == "/_ping":
            return h.reply(200, "OK")
        if path.startswith("/images/") and path.endswith("/json"):
            return h.reply(200, {"Id": "sha256:1"}) if self.has_image else h.reply(404, {"message": "No such image"})
        if path == "/images/create":
            self.has_image = True
            return h.reply(200, {"status": "ok"})
        if path == "/containers/create":
            name = query["name"][0]
            if name in self.containers:
                return h.reply(409, {"message": "name in use"})
            self.creates.append(body)
            self.add(name, body["Labels"], "created")
            self.containers[name]["Ports"] = body["HostConfig"].get("PortBindings") or {}
            return h.reply(201, {"Id": name, "Warnings": []})
        if path == "/containers/json":
            return h.reply(200, [{"Id": n} for n in list(self.containers)])
        m = re.fullmatch(r"/containers/([^/]+)(?:/(\w+))?", path)
        if not m:
            return h.reply(404, {"message": "unknown route"})
        ref, action = m.groups()
        c = self.find(ref)
        if c is None:
            if self.self_mounts is not None and action == "json" and not ref.startswith("emu-portal-user-"):
                return h.reply(200, {"Id": ref, "Mounts": self.self_mounts})
            return h.reply(404, {"message": f"No such container: {ref}"})
        if method == "DELETE":
            del self.containers[ref]
            return h.reply(204)
        if action == "json":
            return h.reply(200, c)
        if action == "start":
            if self.fail_start:
                return h.reply(500, {"message": "error gathering device information: /dev/dri"})
            for binding in (b for bs in c.get("Ports", {}).values() for b in bs):
                if binding["HostPort"] in self.taken_ports:
                    return h.reply(500, {"message": f"failed to bind host port 0.0.0.0:{binding['HostPort']}/udp: address already in use"})
            c["State"]["Status"] = "running"
            labels = c["Config"]["Labels"]
            self._autostart(labels["emu-portal.user"], console_of(labels["emu-portal.game"]).profile)
            return h.reply(204)
        if action == "stop":
            self.calls.append(f"stop timeout={query.get('t', ['?'])[0]}")
            c["State"]["Status"] = "exited"
            return h.reply(204)
        if action == "stats":
            return h.reply(
                200,
                {
                    "cpu_stats": {"cpu_usage": {"total_usage": 300}, "system_cpu_usage": 2000, "online_cpus": 4},
                    "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 1000},
                    "memory_stats": {"usage": 5000, "limit": 9000, "stats": {"inactive_file": 1000}},
                },
            )
        return h.reply(404, {"message": "unknown action"})

    def _autostart(self, user, profile):
        """Behave like autostart.sh: confirm the exit when asked to stop."""
        control = self.users_dir / user / profile / ".emu-portal"
        if not control.is_dir():
            return
        (control / "running").touch()

        def watch():
            end = time.monotonic() + 30
            while time.monotonic() < end:
                if (control / "stop").exists():
                    if self.clean_exit:
                        self.calls.append("melonds saved")
                        (control / "stopped").touch()
                    return
                time.sleep(0.02)

        threading.Thread(target=watch, daemon=True).start()


class FakeSelkies:
    """HTTP and WebSocket on one port, like Selkies."""

    def __init__(self):
        self.requests = []
        self.sockets = 0
        self.last_close = None

    async def __aenter__(self):
        def http(connection, request):
            self.requests.append(request)
            if request.headers.get("Upgrade"):
                return None
            if "gone" in request.path:
                status, reason, body = 404, "Not Found", b"no"
            else:
                status, reason, body = 200, "OK", b"stream page " + request.path.encode()
            headers = Headers()
            headers["Content-Type"] = "text/html"
            headers["Content-Length"] = str(len(body))
            headers["Content-Security-Policy"] = "frame-ancestors 'self'"
            headers["Set-Cookie"] = "a=1; Path=/"
            headers["Set-Cookie"] = "b=2; Path=/"
            headers["Connection"] = "close"
            return Response(status, reason, headers, body)

        async def handler(ws):
            self.sockets += 1
            try:
                async for message in ws:
                    if message == "close-4001":
                        await ws.close(4001, "bye")
                        return
                    if isinstance(message, str) and message.startswith("send "):
                        await ws.send(b"\x07" * int(message[5:]))
                    else:
                        await ws.send(message)
            finally:
                self.sockets -= 1
                self.last_close = ws.close_code

        self.server = await serve(
            handler, "127.0.0.1", 0, process_request=http, subprotocols=["selkies"], max_size=None, compression=None,
            select_subprotocol=lambda _, offered: "selkies" if "selkies" in offered else None,
        )
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        self.server.close()
        await self.server.wait_closed()
