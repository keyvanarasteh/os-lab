"""The portfolio scheduler in the monitor: due checks, one scan, signals, backlog.

The scan and the registry lookup are injected, so no test opens a socket; the
clock is fixed.
"""
from __future__ import annotations

import os

import pytest

from websec import inventory, monitor, portfolio, schedule
from websec.net.rdap import Registration

NOW = 1_796_083_200.0          # 2026-12-01T00:00:00Z


class AllowAll:
    def check(self, kind, host):
        return {"allowed": True, "target": host, "rule": "test", "reason": ""}

    def require(self, kind, host):
        return self.check(kind, host)


@pytest.fixture()
def storage(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBSEC_STORAGE", str(tmp_path / "storage"))
    return tmp_path / "storage"


def document(host: str, grade: str = "A") -> dict:
    return {"target": host, "generated_at": "2026-12-01T00:00:00+00:00", "grade": grade,
            "score": 95, "findings": [], "summary": {"total": 0},
            "modules": [{"id": "ssl_san", "status": "ok", "duration_ms": 1, "findings": 0,
                         "data": {"host": host, "days_left": 5, "bits": 2048, "verified": True,
                                  "not_after": "2026-12-06"}}]}


def registration(host: str) -> Registration:
    return Registration(host=host, source="rdap", expires_at="2026-12-10",
                        status=("clientTransferProhibited",), registrar="Registrar")


def quiet_notifier(events, enabled=True):
    return []


def tick(**kwargs):
    return monitor.tick(clock=lambda: NOW, scope_status=lambda: {"valid": True, "expires": ""},
                        notifier=quiet_notifier, registration=registration, **kwargs)


def add(host: str, **extra):
    return portfolio.add({"host": host, **extra}, guard=AllowAll())


def test_due_checks_run_once_in_one_scan_and_produce_signals(storage):
    add("shop.test", checks={"registration": {"enabled": True, "every": "weekly"}})
    calls = []

    def scan(host, modules, active):
        calls.append((host, tuple(modules), active))
        return document(host)

    result = tick(scan_modules=scan, force_domain="shop.test")
    assert result["portfolioScanned"] and result["portfolioScanned"][0]["host"] == "shop.test"
    host, modules, active = calls[0]
    assert host == "shop.test" and active is False
    # One scan carries every enabled check: the passive modules plus no registration module.
    assert "ssl_san" in modules and "dns_health" in modules and "content_scan" in modules
    assert "port_exposure" not in modules and "tls_health" not in modules
    kinds = sorted(event["kind"] for event in result["newEvents"])
    assert kinds.count("warning") >= 2                    # certificate and registration ladders
    stored = schedule.load()
    summary = schedule.overview(stored, "shop.test", portfolio.get("shop.test"), NOW)
    assert summary["grade"] == "A" and summary["certificate"]["daysLeft"] == 5
    assert summary["registration"]["daysLeft"] == 9
    assert summary["checks"]["tls"]["status"] == "ok"
    assert summary["timeline"][0]["checks"]
    from websec.history import History
    assert len(History().list("shop.test")) == 1


def test_the_same_clock_runs_nothing_twice(storage):
    add("shop.test")
    calls = []
    tick(scan_modules=lambda host, modules, active: calls.append(host) or document(host),
         force_domain="shop.test")
    again = tick(scan_modules=lambda host, modules, active: calls.append(host) or document(host))
    assert calls == ["shop.test"]
    assert again["portfolioScanned"] == []


def test_an_intrusive_check_is_skipped_without_authorization(storage):
    add("held.test", checks={"ports": {"enabled": True}})
    calls = []
    result = tick(scan_modules=lambda host, modules, active: calls.append((modules, active)) or document(host),
                  force_domain="held.test")
    modules, active = calls[0]
    assert "port_exposure" not in modules and active is False
    stored = schedule.overview(schedule.load(), "held.test", portfolio.get("held.test"), NOW)
    assert stored["checks"]["ports"]["status"] == "skipped"
    assert any(event["kind"] == "warning" for event in result["newEvents"])


def test_a_verified_authorized_domain_runs_its_intrusive_check(storage):
    add("auth.test", verified={"method": "dns-txt", "value": "oslab-websec-abcdefgh", "at": ""},
        activeAuthorized=True, checks={"ports": {"enabled": True}, "tls": {"enabled": True}})
    calls = []
    tick(scan_modules=lambda host, modules, active: calls.append((modules, active)) or document(host),
         force_domain="auth.test")
    modules, active = calls[0]
    assert "port_exposure" in modules and active is True


def test_a_backlog_runs_at_most_the_tick_limit_oldest_first(storage):
    for host in ("a.test", "b.test", "c.test"):
        add(host, checks={"tls": {"enabled": True}})
    state = {}
    for host in ("a.test", "b.test", "c.test"):
        state = schedule.record_run(state, host, ["tls"], NOW - 10 * 86400)
    schedule.save(state)
    calls = []
    result = tick(scan_modules=lambda host, modules, active: calls.append(host) or document(host))
    assert len(result["portfolioScanned"]) == schedule.MAX_SCANS_PER_TICK
    assert len(calls) == schedule.MAX_SCANS_PER_TICK
    assert len(set(calls)) == len(calls)


def test_a_damaged_schedule_is_reported_and_never_scanned(storage):
    add("shop.test")
    path = schedule.default_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("{broken")
    result = tick(scan_modules=lambda host, modules, active: document(host), force_domain="shop.test")
    assert "unreadable" in result["scheduleError"]
    assert result["portfolioScanned"] == []
    assert open(path, encoding="utf-8").read() == "{broken"
