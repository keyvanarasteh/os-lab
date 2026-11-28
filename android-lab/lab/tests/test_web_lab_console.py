"""Web Lab console proxy: route allowlist and the engine token, against a fake engine."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONSOLE = ROOT / "console"
if str(CONSOLE) not in sys.path:
    sys.path.insert(0, str(CONSOLE))

import web_api  # noqa: E402


class FakeEngine(BaseHTTPRequestHandler):
    def _answer(self):
        self.server.seen.append((self.command, self.path, self.headers.get("Authorization")))
        body = self.server.health if self.path == "/healthz" else {"ok": True}
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_DELETE = _answer

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._answer()

    def log_message(self, *args):
        pass


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBLAB_DATA_DIR", raising=False)
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeEngine)
    server.seen, server.health = [], {"ok": True, "auth": True}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api = web_api.WebLabAPI(str(tmp_path), port=server.server_address[1])
    storage = tmp_path / "web-lab" / "storage"
    storage.mkdir(parents=True)
    (storage / f"engine-{api.port}.token").write_text("run-token\n")
    yield api, server
    server.shutdown()
    server.server_close()


def forwarded(server):
    return [entry for entry in server.seen if entry[1] != "/healthz"]


def test_every_proxied_method_presents_the_engine_token(engine):
    api, server = engine
    api.get("/api/web/events", {"since": ["4"]})
    api.post("/api/web/windows/1/eval", {"code": "return 1;"})
    api.delete("/api/web/windows/1")
    assert forwarded(server) == [
        ("GET", "/api/web/events?since=4", "Bearer run-token"),
        ("POST", "/api/web/windows/1/eval", "Bearer run-token"),
        ("DELETE", "/api/web/windows/1", "Bearer run-token"),
    ]


def test_the_live_preview_screenshot_is_proxied(engine):
    api, server = engine
    assert api.get("/api/web/windows/12/screenshot", {}) == {"ok": True}
    assert forwarded(server)[0][1] == "/api/web/windows/12/screenshot"


@pytest.mark.parametrize("path", [
    "/api/web/windows/1", "/api/web/windows/x/screenshot", "/api/web/windows/1/screenshot/x",
    "/api/web/windows/1/../screenshot", "/api/web/windows/١/screenshot", "/api/web/engine/stop",
])
def test_other_get_paths_are_refused(engine, path):
    api, server = engine
    with pytest.raises(web_api.WebLabError) as refused:
        api.get(path, {})
    assert refused.value.status == 404
    assert server.seen == []


def test_a_relative_data_dir_resolves_inside_the_lab(engine, tmp_path, monkeypatch):
    api, server = engine
    other = tmp_path / "web-lab" / "elsewhere"
    other.mkdir()
    (other / f"engine-{api.port}.token").write_text("other-token")
    monkeypatch.setenv("WEBLAB_DATA_DIR", "elsewhere")
    api.get("/api/web/windows", {})
    assert forwarded(server)[0][2] == "Bearer other-token"


def test_an_engine_without_authentication_is_refused_but_can_be_stopped(engine):
    api, server = engine
    server.health = {"ok": True}
    for call in (lambda: api.get("/api/web/windows", {}),
                 lambda: api.post("/api/web/windows", {"url": "about:blank"}),
                 lambda: api.delete("/api/web/windows/1"),
                 api.start_engine):
        with pytest.raises(web_api.WebLabError) as refused:
            call()
        assert refused.value.status == 409
    assert forwarded(server) == []
    assert api.stop_engine() == {"stopped": True}
    assert forwarded(server)[0][:2] == ("POST", "/api/web/engine/stop")
