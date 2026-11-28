"""Web Lab MCP actions: confirmation, redaction and result matching, against a fake API."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONSOLE = ROOT / "console"
if str(CONSOLE) not in sys.path:
    sys.path.insert(0, str(CONSOLE))

import mcp_web  # noqa: E402
import oslab  # noqa: E402

ACTIONS = {
    "web_open_window": {"url": "https://a.lab"},
    "web_close_window": {"windowId": 1},
    "web_navigate": {"windowId": 1, "url": "https://a.lab"},
    "web_click": {"windowId": 1, "x": 0.5, "y": 0.5},
    "web_eval": {"windowId": 1, "code": "return 1;"},
    "web_cookies": {"windowId": 1},
    "web_storage": {"windowId": 1},
}


class FakeApi:
    root = str(ROOT)

    def __init__(self):
        self.calls = []

    def get(self, path, query):
        self.calls.append(("GET", path))
        if path.endswith("/screenshot"):
            return {"dataBase64": "Zm9v"}
        if path == "/api/web/overview":
            return {"lastEventSeq": 3}
        return {"events": [
            {"seq": 4, "kind": "cookie", "payload": {"name": "s", "value": "secret"}},
            {"seq": 5, "kind": "eval-result", "payload": {"evalId": "other", "value": "no"}},
            {"seq": 6, "kind": "eval-result", "payload": {"evalId": "ev-1", "value": "1"}},
        ]}

    def post(self, path, body):
        self.calls.append(("POST", path, body))
        if path.endswith("/cookies"):
            return {"cookies": [{"name": "s", "value": "secret", "httpOnly": True}]}
        return {"ok": True, "evalId": "ev-1", "windowId": 1}

    def delete(self, path):
        self.calls.append(("DELETE", path))
        return {"ok": True}


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    monkeypatch.setattr(mcp_web, "_API", fake)
    return fake


def run(name, args):
    return mcp_web.call(name, args, str(ROOT))


@pytest.mark.parametrize("name", sorted(ACTIONS))
@pytest.mark.parametrize("confirm", [None, False, "true", 1])
def test_actions_do_nothing_without_confirmation(api, name, confirm):
    args = dict(ACTIONS[name])
    if confirm is not None:
        args["confirm"] = confirm
    with pytest.raises(oslab.PlanError):
        run(name, args)
    assert api.calls == []


@pytest.mark.parametrize("name", sorted(ACTIONS))
def test_confirmed_actions_reach_the_engine(api, name):
    run(name, dict(ACTIONS[name], confirm=True))
    assert any(call[0] in ("POST", "DELETE") for call in api.calls)


def test_cookie_values_are_redacted_unless_requested(api):
    hidden = run("web_cookies", {"windowId": 1, "confirm": True})
    assert "secret" not in json.dumps(hidden)
    shown = run("web_cookies", {"windowId": 1, "confirm": True, "includeValues": True})
    assert "secret" in json.dumps(shown)
    assert "secret" not in json.dumps(run("web_events", {}))


def test_eval_returns_its_own_result(api):
    reply = run("web_eval", {"windowId": 1, "code": "return 1;", "confirm": True})
    assert reply["structuredContent"] == {"evalId": "ev-1", "value": "1"}


@pytest.mark.parametrize("window", [0, -1, "1", True, "1/../engine/stop"])
def test_window_ids_are_validated(api, window):
    with pytest.raises(oslab.PlanError):
        run("web_close_window", {"windowId": window, "confirm": True})
    assert api.calls == []


def test_screenshot_returns_an_image(api):
    reply = run("web_screenshot", {"windowId": 2})
    # The text fallback and structuredContent feed the widget; the image follows for the host.
    assert json.loads(reply["content"][0]["text"]) == {"windowId": 2, "format": "jpeg", "bytes": 3}
    assert reply["structuredContent"] == {"windowId": 2, "format": "jpeg", "bytes": 3}
    assert reply["content"][1] == {"type": "image", "data": "Zm9v", "mimeType": "image/jpeg"}
    assert reply["_meta"]["ui"]["resourceUri"] == "ui://os-lab/web/widgets/screenshot.html"
