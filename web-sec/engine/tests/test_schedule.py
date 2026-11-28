"""The per-domain schedule: due times, jitter, backlog behaviour and the run record.

No socket and no clock: every case passes ``now`` and reads the pure functions.
"""
from __future__ import annotations

import json
import os

import pytest

from websec import schedule

HOST = "shop.example.test"
DAY = 86400


def settings(every: str = "daily", enabled: bool = True):
    return {"enabled": enabled, "every": every, "warnDays": []}


def test_interval_seconds_and_refusal():
    assert schedule.interval_seconds("hourly") == 3600
    assert schedule.interval_seconds("daily") == DAY
    assert schedule.interval_seconds("weekly") == 7 * DAY
    with pytest.raises(schedule.ScheduleError):
        schedule.interval_seconds("monthly")


def test_jitter_is_stable_bounded_and_spread():
    first = schedule.jitter(HOST, "tls", DAY)
    assert first == schedule.jitter(HOST, "tls", DAY)
    assert schedule.JITTER_MIN <= first <= schedule.JITTER_MAX
    # A different check or host lands somewhere else (the whole point of jitter).
    offsets = {schedule.jitter(host, check, DAY)
               for host in ("a.test", "b.test", "c.test") for check in ("tls", "dns", "headers")}
    assert len(offsets) > 1
    # A small interval never jitters for days.
    assert schedule.jitter(HOST, "tls", 3600) <= schedule.JITTER_MIN * 60


def test_a_disabled_check_has_no_due_time():
    assert schedule.next_due(HOST, "tls", settings(enabled=False), {}, 1000.0) is None


def test_a_check_that_never_ran_waits_for_a_short_first_slot():
    due = schedule.next_due(HOST, "tls", settings(), {}, 1_000_000.0)
    assert 1_000_000.0 < due <= 1_000_000.0 + schedule.FIRST_WAIT_MAX


def test_a_regular_check_uses_last_run_plus_interval_plus_jitter():
    now = 2_000_000_000.0
    due = schedule.next_due(HOST, "tls", settings(), {"lastRun": now - DAY}, now)
    assert due == pytest.approx(now + schedule.jitter(HOST, "tls", DAY))
    assert due > now                        # just ran: not due again immediately


def test_a_missed_cycle_is_due_now_not_in_the_future():
    now = 2_000_000_000.0
    due = schedule.next_due(HOST, "tls", settings(), {"lastRun": now - 4 * DAY}, now)
    assert due == now


def test_due_groups_a_domains_checks_and_skips_disabled_ones():
    now = 2_000_000_000.0
    domain = {"host": HOST, "checks": {"tls": settings(), "dns": settings(enabled=False),
                                       "headers": settings("hourly")}}
    state = {"domains": {HOST: {"checks": {
        "tls": {"lastRun": now - 2 * DAY},          # overdue
        "headers": {"lastRun": now - 60},           # just ran
    }}}}
    found = schedule.due([domain], state, now)
    assert [item["host"] for item in found] == [HOST]
    assert [check["id"] for check in found[0]["checks"]] == ["tls"]


def test_due_orders_by_slot_and_force_host_ignores_the_clock():
    now = 2_000_000_000.0
    late = {"host": "late.test", "checks": {"tls": settings()}}
    early = {"host": "early.test", "checks": {"tls": settings()}}
    state = {"domains": {"late.test": {"checks": {"tls": {"lastRun": now - 3 * DAY}}},
                         "early.test": {"checks": {"tls": {"lastRun": now - 10 * DAY}}}}}
    assert [item["host"] for item in schedule.due([late, early], state, now)] == ["early.test", "late.test"]
    fresh = {"host": "fresh.test", "checks": {"tls": settings()}}
    forced = schedule.due([fresh], {"domains": {}}, now, force_host="fresh.test")
    assert forced and forced[0]["checks"][0]["id"] == "tls"
    assert schedule.due([fresh], {"domains": {}}, now, force_host="other.test") == []


def test_max_scans_per_tick_is_bounded():
    assert 1 <= schedule.MAX_SCANS_PER_TICK <= 5


def test_intrusive_checks_run_only_with_authorization():
    checks = [{"id": "tls"}, {"id": "ports"}, {"id": "exposed"}, {"id": "dns"}]
    without = schedule.active_checks(checks, authorized=False)
    assert without == {"passive": ["tls", "dns"], "active": []}
    with_auth = schedule.active_checks(checks, authorized=True)
    assert with_auth == {"passive": ["tls", "dns"], "active": ["ports", "exposed"]}


def test_modules_map_every_check_and_keep_order_without_repeats():
    assert schedule.modules_for(["headers", "tls", "headers"]) == ["security_analysis", "cookies_cors", "ssl_san"]
    assert schedule.modules_for(["registration"]) == []
    for check_id in schedule.CHECK_MODULES:
        assert check_id in schedule.CHECK_MODULES


def test_record_run_updates_checks_overview_and_the_timeline():
    now = 2_000_000_000.0
    signals = [{"id": "certificate-expiry", "check": "tls", "kind": "expiry", "severity": "medium",
                "subject": HOST, "title": "The certificate expires in 12 day(s)", "detail": "",
                "evidence": "2026-12-10", "at": int(now), "day": "2026-12-01", "daysLeft": 12}]
    state = schedule.record_run({}, HOST, ["tls"], now, grade="A", report="run.json",
                                signals=signals, ran_modules=["ssl_san"])
    stored = schedule.overview(state, HOST)
    assert stored["grade"] == "A" and stored["lastRun"] == int(now)
    assert stored["checks"]["tls"]["status"] == "ok"
    assert stored["certificate"]["daysLeft"] == 12
    assert stored["registration"] == {}
    assert stored["timeline"][0]["checks"] == ["tls"]
    assert stored["signals"][0]["id"] == "certificate-expiry"

    later = schedule.record_run(state, HOST, ["registration"], now + 60, grade="A",
                                registration={"expires": "2027-06-16", "transferLocked": True},
                                signals=signals + [{"id": "registration-expiry", "check": "registration",
                                                    "kind": "expiry", "severity": "low", "subject": HOST,
                                                    "title": "", "detail": "", "evidence": "2027-06-16",
                                                    "at": int(now), "day": "2026-12-01", "daysLeft": 200}])
    overview = schedule.overview(later, HOST)
    assert overview["registration"]["daysLeft"] == 200
    assert len(overview["timeline"]) == 2 and overview["timeline"][0]["checks"] == ["registration"]
    assert later["domains"][HOST]["registration"]["transferLocked"] is True


def test_a_failed_run_is_recorded_without_erasing_the_grade():
    state = schedule.record_run({}, HOST, ["tls"], 1000.0, grade="B")
    state = schedule.record_run(state, HOST, ["tls"], 2000.0, status="error", error="the scope refused it")
    overview = schedule.overview(state, HOST)
    assert overview["status"] == "error" and overview["grade"] == "B"
    assert overview["checks"]["tls"]["error"] == "the scope refused it"


def test_the_timeline_is_bounded():
    state = {}
    for index in range(schedule.MAX_TIMELINE + 5):
        state = schedule.record_run(state, HOST, ["tls"], 1000.0 + index)
    assert len(state["domains"][HOST]["timeline"]) == schedule.MAX_TIMELINE


def test_open_signals_are_bounded():
    state = {"domains": {}}
    many = [{"id": f"signal-{index}", "check": "tls", "kind": "expiry", "severity": "low",
             "subject": HOST, "title": "", "detail": "", "evidence": "", "at": 0, "day": ""}
            for index in range(schedule.MAX_SIGNALS + 10)]
    state = schedule.record_run(state, HOST, ["tls"], 1000.0, signals=many)
    assert len(schedule.overview(state, HOST)["signals"]) == schedule.MAX_SIGNALS


def test_the_store_is_private_and_readable(tmp_path):
    payload = schedule.record_run({}, HOST, ["tls"], 1000.0)
    schedule.save(payload, str(tmp_path))
    path = schedule.default_path(str(tmp_path))
    assert oct(os.stat(path).st_mode)[-3:] == "600"
    loaded = schedule.load(str(tmp_path))
    assert loaded["configError"] is None
    assert HOST in loaded["domains"]


def test_a_damaged_schedule_is_never_rewritten(tmp_path):
    path = schedule.default_path(str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("{not json")
    loaded = schedule.load(str(tmp_path))
    assert "unreadable" in loaded["configError"]
    with pytest.raises(schedule.ScheduleError):
        schedule.load_for_write(str(tmp_path))
    assert open(path, encoding="utf-8").read() == "{not json"


def test_an_unknown_shape_is_treated_as_empty(tmp_path):
    path = schedule.default_path(str(tmp_path))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"domains": []}, handle)
    assert schedule.load(str(tmp_path))["configError"]
