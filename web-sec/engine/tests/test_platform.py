"""Platform behaviour: system resolvers, the resolver record in a report, and notifications.

Everything here runs offline: the Windows resolver command and the notifier are fixed
argv, so a test can substitute the process without a Windows host.
"""
from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from conftest import ZONE, FakeDns, FakeHttp, make_context, page
from websec import notify
from websec.config import Options
from websec.net import dns
from websec.report import build
from websec.runner import run_scan


@pytest.fixture(autouse=True)
def _no_system_cache():
    """Each test starts from an empty resolver cache and leaves one behind for the next code."""
    dns._SYSTEM_CACHE = None
    yield
    dns._SYSTEM_CACHE = None


# ── resolvers ────────────────────────────────────────────────────────────────

def test_windows_resolvers_are_read_with_one_fixed_command(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "10.0.0.53\n8.8.4.4\nnot-an-address\n", "")

    monkeypatch.setattr(dns.sys, "platform", "win32")
    monkeypatch.setattr(dns.subprocess, "run", fake_run)
    servers, source = dns.system_servers()
    assert servers == ["10.0.0.53", "8.8.4.4"]
    assert source == "windows"
    assert calls[0][:4] == ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
    assert "Get-DnsClientServerAddress" in calls[0][4]


def test_a_windows_command_that_fails_is_not_treated_as_configured(monkeypatch):
    monkeypatch.setattr(dns.sys, "platform", "win32")
    monkeypatch.setattr(dns.subprocess, "run",
                        lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1, "", "denied"))
    servers, source = dns.system_servers()
    assert (servers, source) == (["1.1.1.1", "9.9.9.9"], "fallback")
    resolver = dns.Resolver()
    assert resolver.fallback is True and resolver.source == "fallback"


def test_without_a_system_list_the_client_falls_back_and_marks_it(monkeypatch):
    monkeypatch.setattr(dns, "_windows_servers", lambda: [])
    monkeypatch.setattr(dns, "_resolv_conf_servers", lambda: [])
    assert dns.system_servers() == (["1.1.1.1", "9.9.9.9"], "fallback")
    assert dns.Resolver().fallback is True
    assert dns.Resolver(servers=["10.0.0.53"]).fallback is False


def test_the_report_names_the_resolvers_and_the_fallback():
    context = make_context(http=FakeHttp({f"https://{ZONE}/": page("<html lang='en'><title>Example test page for the report</title></html>")}))
    context.dns = FakeDns()
    context.dns.servers = ["1.1.1.1", "9.9.9.9"]
    context.dns.source = "fallback"
    context.dns.fallback = True
    document = build(run_scan(Options.build(ZONE, modules="security_txt"), context=context))
    assert document["resolver"] == {"servers": ["1.1.1.1", "9.9.9.9"], "source": "fallback",
                                   "fallback": True}


def test_a_fixture_without_a_resolver_adds_nothing_to_the_report():
    context = make_context(http=FakeHttp({f"https://{ZONE}/": page("<html lang='en'></html>")}))
    document = build(run_scan(Options.build(ZONE, modules="security_txt"), context=context))
    assert "resolver" not in document


# ── notifications ────────────────────────────────────────────────────────────

EVENT = {"kind": "warning", "target": "example.test", "message": "CSP is missing"}


def test_windows_notifications_use_a_fixed_script_and_text_in_the_environment():
    argv = notify.command("Web Sec Lab: example.test got worse", "CSP is missing", platform="win32",
                          which=lambda name: r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    assert argv[:2] == ["powershell", "-NoProfile"]
    assert not any("example.test" in part or "CSP" in part for part in argv), "text is not spliced in"
    assert "ToastNotificationManager" in argv[-1] and "SecurityElement]::Escape" in argv[-1]
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)

    result = notify.send(EVENT, platform="win32", which=lambda name: "powershell", run=fake_run)
    assert result == {"status": "sent", "reason": ""}
    environment = calls[0][1]["env"]
    assert environment["OSLAB_NOTIFY_TITLE"].startswith("Web Sec Lab: example.test")
    assert environment["OSLAB_NOTIFY_MESSAGE"].startswith("CSP is missing")


def test_a_system_without_a_notifier_says_alerts_stay_in_the_dashboard():
    assert notify.command("t", "m", platform="win32", which=lambda name: None) is None
    availability = notify.availability(platform="win32", which=lambda name: None)
    assert availability["available"] is False and "dashboard" in str(availability["reason"])
    assert notify.availability(platform="darwin", which=lambda name: "/usr/bin/notify-send")["available"] is True


def test_a_failing_notifier_is_reported_not_raised():
    result = notify.send(EVENT, platform="darwin", which=lambda name: "/usr/bin/osascript",
                         run=lambda argv, **kwargs: SimpleNamespace(returncode=1))
    assert result["status"] == "failed" and "1" in result["reason"]
