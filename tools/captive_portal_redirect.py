#!/usr/bin/env python3
from __future__ import annotations

import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


PORTAL_URL = os.environ.get("PORTAL_URL", "http://10.42.0.1:8000/")
HOST = os.environ.get("PORTAL_HOST", "0.0.0.0")
PORT = int(os.environ.get("PORTAL_PORT", "80"))


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class PortalRedirectHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self._redirect()

    def do_HEAD(self):  # noqa: N802
        self._redirect(body=False)

    def do_POST(self):  # noqa: N802
        self._redirect()

    def _redirect(self, body: bool = True) -> None:
        content = (
            "<!doctype html><meta charset='utf-8'>"
            "<meta http-equiv='refresh' content='0;url=%s'>"
            "<a href='%s'>Open SmartHome</a>" % (PORTAL_URL, PORTAL_URL)
        ).encode("utf-8")
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", PORTAL_URL)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content) if body else 0))
        self.end_headers()
        if body:
            self.wfile.write(content)

    def log_message(self, fmt, *args) -> None:
        return


def main() -> None:
    server = ReusableHTTPServer((HOST, PORT), PortalRedirectHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()
