"""HA Deploy app: status check, deploy/publish endpoints, ingress UI.

The live deploy implementation lives in deploy.py and the publish
implementation in publish.py; this file keeps the HTTP server and routes only.
Every expected domain outcome is JSON with status 200; 500 is reserved for the
last-resort route crash.
"""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import os
import threading
from urllib.parse import parse_qs, urlsplit

import deploy as deploy_module
import git_state
import ha_core
import publish as publish_module
from typing_extensions import override

logging.basicConfig(format="%(levelname)s: %(message)s", level=logging.INFO)

GIT_DIR = git_state.GIT_DIR
TEST_FILE = os.path.join(GIT_DIR, "ha-deploy-test.txt")
SSH_KEY = git_state.SSH_KEY
PORT = 8099
_MUTATION_LOCK = threading.Lock()

# UI served at GET /. Read once at startup; a missing file fails fast here
# rather than 500ing on every page load.
_INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
try:
    with open(_INDEX_FILE, encoding="utf-8") as f:
        INDEX_HTML = f.read()
except OSError as e:
    raise SystemExit(f"index.html missing next to server.py: {e}") from e

_WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
_WEB_ASSETS: dict[str, tuple[bytes, str]] = {}
for _route, _filename, _content_type in (
    ("/web/main.js", "main.js", "text/javascript; charset=utf-8"),
    ("/web/styles.css", "styles.css", "text/css; charset=utf-8"),
):
    try:
        with open(os.path.join(_WEB_DIR, _filename), "rb") as f:
            _WEB_ASSETS[_route] = (f.read(), _content_type)
    except OSError as e:
        raise SystemExit(f"web asset {_filename} missing next to server.py: {e}") from e


class Handler(BaseHTTPRequestHandler):
    """HTTP routes for the UI, status checks, deploy, and publish."""

    def _send_json(self, payload: bytes, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _send_publish_crash(self, exc: Exception) -> None:
        logging.getLogger(__name__).exception(
            "PUBLISH: unexpected error (last-resort catch)"
        )
        payload = (
            publish_module.PublishRouteCrash(reason=repr(exc))
            .model_dump_json()
            .encode()
        )
        self._send_json(payload, status=500)

    def _read_body(self) -> str:
        length = self.headers.get("Content-Length")
        if length is None:
            return ""
        try:
            size = int(length)
        except ValueError:
            return ""
        if size <= 0:
            return ""
        return self.rfile.read(size).decode("utf-8", errors="replace")

    def do_GET(self):
        """Route GET: /health, /debug, /status, /publish/*, /."""
        parsed = urlsplit(self.path)
        request_path = parsed.path
        if request_path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"ok")
            return
        if request_path == "/debug":
            info = {
                "root": sorted(os.listdir("/")),
                "homeassistant_exists": os.path.exists(GIT_DIR),
                "ssh_key_exists": os.path.exists(SSH_KEY),
            }
            if os.path.exists(GIT_DIR):
                info["homeassistant_contents"] = sorted(os.listdir(GIT_DIR))
            data = json.dumps(info, indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if request_path == "/status":
            result = git_state.status_view(git_state.derive_git_env())
            self._send_json(result.model_dump_json().encode())
            return
        if request_path in _WEB_ASSETS:
            data, content_type = _WEB_ASSETS[request_path]
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
            return
        if request_path == "/publish/preview":
            try:
                with _MUTATION_LOCK:
                    result = publish_module.preview(git_state.derive_git_env())
            except Exception as e:
                self._send_publish_crash(e)
            else:
                self._send_json(result.model_dump_json().encode())
            return
        if request_path == "/publish/diff":
            paths = parse_qs(parsed.query).get("path", [])
            if len(paths) != 1:
                result = publish_module.PublishDiffFailed(
                    reason="exactly one path query parameter is required"
                )
            else:
                try:
                    result = publish_module.diff(paths[0], git_state.derive_git_env())
                except Exception as e:
                    self._send_publish_crash(e)
                    return
            self._send_json(result.model_dump_json().encode())
            return
        if request_path == "/":
            data = INDEX_HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        """Route POST: /create, /core/check, /deploy, /publish, /publish/push."""
        if self.path == "/create":
            if not os.path.exists(GIT_DIR):
                result = {"ok": False, "error": f"{GIT_DIR} not mounted"}
            else:
                try:
                    with open(TEST_FILE, "w") as f:
                        f.write("OHAI\n")
                    result = {"ok": True, "path": TEST_FILE}
                except Exception as e:
                    result = {"ok": False, "error": str(e)}
            data = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path == "/publish":
            raw = self._read_body()
            try:
                with _MUTATION_LOCK:
                    result = publish_module.publish(raw, git_state.derive_git_env())
            except Exception as e:
                self._send_publish_crash(e)
            else:
                self._send_json(result.model_dump_json().encode())
            return

        if self.path == "/publish/push":
            try:
                with _MUTATION_LOCK:
                    result = publish_module.retry_push(git_state.derive_git_env())
            except Exception as e:
                self._send_publish_crash(e)
            else:
                self._send_json(result.model_dump_json().encode())
            return

        if self.path == "/core/check":
            # check_core() never lets errors escape; this catch is the
            # last-resort guarantee that /core/check always answers with JSON.
            try:
                result = ha_core.check_core()
            except Exception as e:
                logging.getLogger(__name__).exception(
                    "CHECK: unexpected error (last-resort catch)"
                )
                payload = (
                    ha_core.CoreCheckRouteCrash(reason=repr(e))
                    .model_dump_json()
                    .encode()
                )
                self._send_json(payload, status=500)
            else:
                self._send_json(result.model_dump_json().encode())
            return

        if self.path == "/deploy":
            # deploy() never lets errors escape its steps; this catch is the
            # last-resort guarantee that /deploy always answers with JSON.
            try:
                with _MUTATION_LOCK:
                    result = deploy_module.deploy()
            except Exception as e:
                logging.getLogger(__name__).exception(
                    "DEPLOY: unexpected error (last-resort catch)"
                )
                payload = (
                    deploy_module.RouteCrash(reason=repr(e)).model_dump_json().encode()
                )
                self._send_json(payload, status=500)
            else:
                self._send_json(result.model_dump_json().encode())
            return

        self.send_response(404)
        self.end_headers()

    @override
    def log_message(self, format: str, *args: object) -> None:
        """Silence default per-request access logging."""


if __name__ == "__main__":
    httpd = HTTPServer(("0.0.0.0", PORT), Handler)
    logging.getLogger(__name__).info("HA Deploy listening on %s", PORT)
    httpd.serve_forever()
