"""Serve the official OSWorld user simulator to the Co-CUA service.

For human-in-the-loop tasks the simulator object lives in the runner
process (env.user_simulator). While one task call is in flight, this
bridge exposes it over a small loopback HTTP endpoint:

    POST {base_url}/ask   {"question": "<str>"}   -> {"answer": "<str>"}

The service calls it whenever the agent asks the user a question. The
simulator itself is the official OSWorld implementation, unmodified.

Set COCUA_ASK_BRIDGE_HOST to an address the service can reach (default
0.0.0.0) and COCUA_ASK_BRIDGE_ADVERTISE_HOST to the address placed in the
request (default: the machine's primary outbound IP).
"""

from __future__ import annotations

import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable


def _primary_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))  # no traffic sent; picks the route
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class AskUserBridge:
    def __init__(
        self,
        respond: Callable[[str], str],
        host: str | None = None,
        port: int = 0,
        advertise_host: str | None = None,
    ) -> None:
        self._respond = respond
        host = host or os.environ.get("COCUA_ASK_BRIDGE_HOST", "0.0.0.0")
        self._advertise_host = (
            advertise_host
            or os.environ.get("COCUA_ASK_BRIDGE_ADVERTISE_HOST")
            or _primary_ip()
        )
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                if self.path != "/ask":
                    self.send_error(404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length) or b"{}")
                    question = str(payload.get("question", ""))
                    answer = str(bridge._respond(question))
                    body = json.dumps({"answer": answer}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except Exception as exc:  # noqa: BLE001
                    body = json.dumps({"error": str(exc)}).encode("utf-8")
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            def log_message(self, *args):  # silence default stderr access log
                pass

        self._server = ThreadingHTTPServer((host, port), Handler)
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._server.server_address[1]

    def url_for_service(self) -> str:
        return f"http://{self._advertise_host}:{self.port}/ask"

    def start(self) -> None:
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=10)