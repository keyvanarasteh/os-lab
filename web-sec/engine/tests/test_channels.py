"""Notification channels: routing, quiet hours, digests, lifecycle, and no secrets.

Every case injects the senders, so no test opens a socket or touches a keychain.
"""
from __future__ import annotations

import json
import os
import stat
from datetime import datetime

import pytest

from websec import channels, vault

NOW = 1_795_000_000.0
EVENT = {"at": int(NOW), "kind": "critical", "target": "shop.test", "severity": "critical",
         "message": "The certificate expires today.", "signal": "certificate-expiry|shop.test"}


def at(hour: int, minute: int = 0):
    return lambda stamp: datetime(2026, 12, 1, hour, minute)


def recorder():
    calls = []

    def sender(name):
        def send(events, channel, now):
            calls.append((name, len(events), [event["kind"] for event in events]))
            return {"status": "sent", "reason": ""}
        return send
    return calls, {"desktop": sender("desktop"), "email": sender("email"), "webhook": sender("webhook")}


@pytest.fixture()
def storage(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBSEC_STORAGE", str(tmp_path / "storage"))
    return tmp_path / "storage"


# ── config ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("config, message", [
    ({"channels": {"pager": {"enabled": True}}}, "unknown channel"),
    ({"channels": {"email": {"enabled": True, "to": "", "host": "smtp.test"}}}, "recipient"),
    ({"channels": {"email": {"enabled": True, "to": "a@b.test", "host": "smtp.test", "starttls": False}}}, "STARTTLS"),
    ({"channels": {"email": {"port": 0}}}, "1-65535"),
    ({"channels": {"webhook": {"enabled": True}}}, "not configured"),
    ({"quietHours": {"from": "22:00"}}, "both a start and an end"),
    ({"quietHours": {"from": "25:00", "to": "07:00"}}, "HH:MM"),
    ({"digest": {"every": "hourly"}}, "immediate or daily"),
    ({"digest": {"hour": 24}}, "0-23"),
    ({"route": {"channels": []}}, "list of 1-4"),
    ({"route": {"channels": ["pager"]}}, "unknown channel"),
    ({"routes": {"shop.test": {"channels": ["inbox"], "minimum": "loud"}}}, "minimum"),
    ({"shout": True}, "unknown key"),
])
def test_config_refuses_what_cannot_work(config, message, monkeypatch):
    monkeypatch.setattr(vault, "configured", lambda name, **kwargs: False)
    with pytest.raises(channels.ChannelError, match=message):
        channels.validate_config(config, check_secrets=True)


def test_defaults_are_off_for_the_channels_that_leave_the_machine():
    config = channels.default_config()
    assert config["channels"]["desktop"]["enabled"] is True
    assert config["channels"]["inbox"]["enabled"] is True
    assert config["channels"]["email"]["enabled"] is False
    assert config["channels"]["webhook"]["enabled"] is False
    assert config["route"] == {"channels": ["inbox", "desktop"], "minimum": "medium"}


def test_a_per_domain_route_wins_over_the_default():
    config = channels.validate_config({"route": {"channels": ["inbox"], "minimum": "low"},
                                       "routes": {"shop.test": {"channels": ["email"], "minimum": "medium"}}})
    assert channels.route_for(config, "shop.test")["channels"] == ["email"]
    assert channels.route_for(config, "other.test")["channels"] == ["inbox"]


# ── pure routing ────────────────────────────────────────────────────────────

def test_severity_comes_from_the_event_and_the_kind():
    assert channels.severity_of({"severity": "high"}) == "high"
    assert channels.severity_of({"kind": "critical"}) == "critical"
    assert channels.severity_of({"kind": "warning"}) == "high"
    assert channels.at_least("critical", "high") and not channels.at_least("medium", "high")


def test_quiet_hours_wrap_midnight_and_can_be_off():
    window = {"from": "22:00", "to": "07:00"}
    assert channels.quiet(window, NOW, at(23, 30))
    assert channels.quiet(window, NOW, at(6, 59))
    assert not channels.quiet(window, NOW, at(7, 0))
    assert not channels.quiet(window, NOW, at(12, 0))
    assert not channels.quiet({"from": "", "to": ""}, NOW, at(23, 30))
    assert not channels.quiet({"from": "08:00", "to": "08:00"}, NOW, at(8, 0))


# ── delivery ────────────────────────────────────────────────────────────────

def test_a_critical_event_is_stored_and_sent_to_the_route(storage):
    calls, senders = recorder()
    result = channels.deliver([EVENT], root=str(storage), now=NOW, senders=senders, local=at(23, 30))
    assert result["stored"] == 1 and result["resolved"] == 0
    assert [name for name, _, _ in calls] == ["desktop"]
    inbox = channels.inbox_view(str(storage), now=NOW)
    assert inbox["items"][0]["severity"] == "critical" and inbox["counts"]["open"] == 1


def test_quiet_hours_hold_a_non_critical_event_and_release_it_later(storage):
    calls, senders = recorder()
    config = channels.validate_config({"quietHours": {"from": "22:00", "to": "07:00"}})
    warning = {**EVENT, "kind": "warning", "severity": "high"}
    channels.deliver([warning], config=config, root=str(storage), now=NOW, senders=senders, local=at(23, 30))
    assert calls == []
    stored = channels.load_inbox(str(storage))["items"][0]
    assert stored.get("pending") is True
    channels.deliver([], config=config, root=str(storage), now=NOW + 3600, senders=senders, local=at(8, 0))
    assert [name for name, _, _ in calls] == ["desktop"]
    assert "pending" not in channels.load_inbox(str(storage))["items"][0]


def test_a_daily_digest_waits_for_its_hour_and_sends_once(storage):
    calls, senders = recorder()
    config = channels.validate_config({"digest": {"every": "daily", "hour": 8}})
    warning = {**EVENT, "kind": "warning", "severity": "high"}
    channels.deliver([warning], config=config, root=str(storage), now=NOW, senders=senders, local=at(7, 0))
    assert calls == []
    channels.deliver([], config=config, root=str(storage), now=NOW + 3600, senders=senders, local=at(8, 30))
    assert [name for name, _, _ in calls] == ["desktop"]
    calls.clear()
    channels.deliver([], config=config, root=str(storage), now=NOW + 7200, senders=senders, local=at(11, 0))
    assert calls == []


def test_a_recovered_event_resolves_the_matching_item(storage):
    calls, senders = recorder()
    channels.deliver([EVENT], root=str(storage), now=NOW, senders=senders, local=at(12, 0))
    result = channels.deliver([{"at": int(NOW) + 60, "kind": "recovered", "target": "shop.test",
                                "signal": "certificate-expiry|shop.test", "severity": "info", "message": "fixed"}],
                              root=str(storage), now=NOW + 60, senders=senders, local=at(12, 1))
    assert result["resolved"] == 1
    assert channels.inbox_view(str(storage), now=NOW + 60)["items"] == []


def test_an_escalation_bumps_the_open_item_and_sends_again(storage):
    calls, senders = recorder()
    channels.deliver([{**EVENT, "kind": "warning", "severity": "high"}], root=str(storage), now=NOW,
                     senders=senders, local=at(12, 0))
    channels.deliver([EVENT], root=str(storage), now=NOW + 60, senders=senders, local=at(12, 1))
    item = channels.inbox_view(str(storage), now=NOW + 60)["items"][0]
    assert item["escalations"] == 1 and item["severity"] == "critical"
    assert len(calls) == 2


def test_routing_minimum_filters_what_leaves_the_machine(storage):
    calls, senders = recorder()
    config = channels.validate_config({"route": {"channels": ["inbox", "desktop"], "minimum": "high"}})
    channels.deliver([{**EVENT, "kind": "reminder", "severity": "medium"}], config=config,
                     root=str(storage), now=NOW, senders=senders, local=at(12, 0))
    assert calls == []                     # below the route's minimum
    assert len(channels.inbox_view(str(storage), now=NOW)["items"]) == 1


# ── lifecycle ───────────────────────────────────────────────────────────────

def test_acknowledge_snooze_and_resolve_move_an_item(storage):
    _, senders = recorder()
    channels.deliver([EVENT], root=str(storage), now=NOW, senders=senders, local=at(12, 0))
    item_id = channels.inbox_view(str(storage), now=NOW)["items"][0]["id"]
    assert channels.snooze(str(storage), item_id, days=1, now=NOW)["snoozed"] == item_id
    assert channels.inbox_view(str(storage), now=NOW)["counts"] == {"snoozed": 1}
    # A snoozed item is open again once its day passes.
    assert channels.inbox_view(str(storage), now=NOW + 86401)["counts"] == {"open": 1}
    assert channels.acknowledge(str(storage), [], all_open=True, now=NOW + 86401)["acknowledged"] == 1
    assert channels.inbox_view(str(storage), status="acknowledged", now=NOW + 86401)["items"]
    assert channels.resolve(str(storage), item_id, now=NOW + 86401)["resolved"] == item_id
    assert channels.inbox_view(str(storage), status="resolved", now=NOW + 86401)["counts"].get("resolved") == 1


def test_snooze_validates_its_arguments(storage):
    _, senders = recorder()
    channels.deliver([EVENT], root=str(storage), now=NOW, senders=senders, local=at(12, 0))
    item_id = channels.inbox_view(str(storage), now=NOW)["items"][0]["id"]
    with pytest.raises(channels.ChannelError):
        channels.snooze(str(storage), item_id, days=0, now=NOW)
    with pytest.raises(channels.ChannelError):
        channels.snooze(str(storage), "ntf-0000000000", days=1, now=NOW)
    with pytest.raises(channels.ChannelError):
        channels.resolve(str(storage), "ntf-0000000000", now=NOW)


# ── secrets and stores ──────────────────────────────────────────────────────

def test_the_public_view_never_carries_a_secret_or_its_source(storage, monkeypatch):
    channels.save_config({"channels": {"email": {"enabled": False}}}, root=str(storage))
    monkeypatch.setattr(vault, "configured", lambda name, **kwargs: name == vault.DEFAULT_SMTP)
    view = channels.public_view(str(storage))
    text = json.dumps(view)
    assert "passwordEnv" not in text and "urlEnv" not in text
    assert view["config"]["channels"]["email"]["secretConfigured"] is True
    assert view["config"]["channels"]["webhook"]["secretConfigured"] is False


def test_the_stores_are_private_and_a_damaged_config_is_never_rewritten(storage):
    channels.save_config({"channels": {"desktop": {"enabled": False}}}, root=str(storage))
    path = channels.config_path(str(storage))
    assert stat.S_IMODE(os.stat(path).st_mode) & 0o077 == 0
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("{not json")
    loaded = channels.load_config(str(storage))
    assert "unreadable" in loaded["configError"]
    with pytest.raises(channels.ChannelError):
        channels.deliver([EVENT], root=str(storage), now=NOW, senders={}, local=at(12, 0))
    assert open(path, encoding="utf-8").read() == "{not json"


def test_a_test_message_uses_the_injected_sender_and_no_store(storage):
    calls, senders = recorder()
    result = channels.test_channel("webhook", root=str(storage), now=NOW, senders=senders)
    assert result["status"] == "sent" and calls[0][0] == "webhook"
    with pytest.raises(channels.ChannelError):
        channels.test_channel("pager", root=str(storage), now=NOW, senders=senders)



# ── regressions ─────────────────────────────────────────────────────────────

def send(storage, events, at_hour=12, offset=0, config=None):
    calls, senders = recorder()
    result = channels.deliver(events, config=config, root=str(storage), now=NOW + offset,
                              senders=senders, local=at(at_hour))
    return calls, result


@pytest.mark.parametrize("channel", [
    {"email": {"passwordEnv": "AWS_SECRET_ACCESS_KEY"}},
    {"email": {"passwordEnv": "OSLAB_WEBSEC_WEBHOOK_URL"}},
    {"email": {"starttls": False}},
    {"webhook": {"urlEnv": "GITHUB_TOKEN"}},
])
def test_a_config_cannot_name_another_programs_secret(channel):
    with pytest.raises(channels.ChannelError):
        channels.validate_config({"channels": channel})


def test_a_missing_webhook_secret_blocks_saving_but_not_delivery(storage, monkeypatch):
    monkeypatch.setattr(vault, "configured", lambda name, **kwargs: True)
    channels.save_config({"channels": {"webhook": {"enabled": True}}}, root=str(storage), merge=True)
    monkeypatch.setattr(vault, "configured", lambda name, **kwargs: False)
    calls, result = send(storage, [EVENT])
    assert result["stored"] == 1 and "desktop" in [name for name, _, _ in calls]
    with pytest.raises(channels.ChannelError):
        channels.save_config({"channels": {"webhook": {"enabled": True}}}, root=str(storage), merge=True)


def test_a_merge_keeps_what_the_change_leaves_out(storage):
    channels.save_config({"quietHours": {"from": "22:00", "to": "07:00"}}, root=str(storage), merge=True)
    saved = channels.save_config({"channels": {"desktop": {"enabled": False}}}, root=str(storage), merge=True)
    assert saved["config"]["quietHours"] == {"from": "22:00", "to": "07:00"}


def test_a_recovery_without_a_signal_closes_only_that_target(storage):
    other = {"at": int(NOW), "kind": "warning", "target": "other.test", "message": "worse"}
    mine = {**other, "target": "shop.test"}
    send(storage, [other, mine])
    _, result = send(storage, [{"at": int(NOW), "kind": "recovered", "target": "shop.test", "message": "ok"}])
    assert result["resolved"] == 1
    assert [item["target"] for item in channels.inbox_view(str(storage), now=NOW)["items"]] == ["other.test"]


def test_an_acknowledged_item_is_not_repeated_but_a_worse_one_reopens_it(storage):
    warning = {"at": int(NOW), "kind": "warning", "target": "shop.test", "message": "worse"}
    send(storage, [warning])
    channels.acknowledge(str(storage), [], all_open=True, now=NOW)
    calls, result = send(storage, [{**warning, "kind": "reminder"}])
    assert calls == [] and result["stored"] == 0
    calls, _ = send(storage, [{**warning, "kind": "escalated"}])
    assert [name for name, _, _ in calls] == ["desktop"]
    assert channels.inbox_view(str(storage), now=NOW)["counts"] == {"open": 1}


def test_a_reminder_never_makes_a_critical_item_milder(storage):
    send(storage, [{"at": int(NOW), "kind": "critical", "target": "shop.test", "message": "bad"}])
    send(storage, [{"at": int(NOW), "kind": "reminder", "target": "shop.test", "message": "still"}])
    assert channels.inbox_view(str(storage), now=NOW)["items"][0]["severity"] == "critical"


def test_an_escalation_in_quiet_hours_is_held_not_lost(storage):
    config = channels.validate_config({"quietHours": {"from": "22:00", "to": "07:00"}})
    warning = {**EVENT, "kind": "warning", "severity": "medium"}
    send(storage, [warning], config=config)
    calls, result = send(storage, [{**warning, "kind": "escalated", "severity": "high"}], 23, config=config)
    assert calls == [] and result["held"] == 1
    calls, result = send(storage, [], 8, 3600, config=config)
    assert [name for name, _, _ in calls] == ["desktop"] and result["held"] == 0


def test_ordinary_events_travel_with_a_critical_one(storage):
    calls, _ = send(storage, [EVENT, {**EVENT, "kind": "warning", "severity": "high", "signal": "other|shop.test"}])
    assert calls[0][1] == 2


def test_an_unhandled_signal_is_reminded_once_per_period(storage):
    warning = {**EVENT, "kind": "warning", "severity": "high"}
    send(storage, [warning])
    calls, _ = send(storage, [], offset=3600)
    assert calls == []
    calls, _ = send(storage, [], offset=86400)
    assert calls == [("desktop", 1, ["reminder"])]
    calls, _ = send(storage, [], offset=86400 + 60)
    assert calls == []


@pytest.mark.parametrize("url, addresses", [
    ("http://hooks.example.com/x", ["93.184.216.34"]),
    ("https://2130706433/x", ["127.0.0.1"]),
    ("https://intranet/x", ["10.0.0.2"]),
    ("https://hooks.example.com/x", ["127.0.0.1"]),
    ("https://hooks.example.com/x", ["93.184.216.34", "169.254.169.254"]),
    ("https://hooks.example.com:8443/x", ["93.184.216.34"]),
])
def test_a_webhook_to_a_private_or_odd_address_is_refused(url, addresses, monkeypatch):
    monkeypatch.setattr(vault, "read", lambda name, **kwargs: url)
    posted = []
    result = channels.send_webhook([EVENT], {"format": "slack"}, NOW, post=posted.append,
                                   resolve=lambda *a, **k: [(0, 0, 0, "", (address, 443)) for address in addresses])
    assert result["status"] == "failed" and posted == []


def test_a_webhook_never_follows_a_redirect():
    assert channels._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere.test") is None


def test_the_command_line_takes_another_labs_warnings_on_stdin(storage, monkeypatch, capsys):
    import io

    from websec import cli
    event = {**EVENT, "kind": "warning", "severity": "medium", "signal": "cve|shop.test|CVE-2024-0001|nginx"}
    monkeypatch.setattr(channels, "DEFAULT_SENDERS", recorder()[1])
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps([event])))
    assert cli.main(["notify", "deliver", "--stdin", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["stored"] == 1
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"not": "a list"})))
    assert cli.main(["notify", "deliver", "--stdin", "--json"]) == 2
