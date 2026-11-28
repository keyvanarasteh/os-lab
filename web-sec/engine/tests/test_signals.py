"""Expiry and lock signals: pure evaluation against an injected clock."""
from __future__ import annotations

import pytest

from websec import signals

NOW = 1_796_083_200.0          # 2026-12-01T00:00:00Z


def certificate(**values):
    base = {"host": "shop.example.test", "available": True, "days_left": 45, "bits": 4096,
            "verified": True, "not_after": "2027-01-15", "issuer": "Example CA"}
    base.update(values)
    return base


def registration(**values):
    base = {"host": "shop.example.test", "source": "rdap", "expires": "2027-04-02",
            "status": ["active", "clienttransferprohibited"], "transferLocked": True,
            "registrar": "Example Registrar"}
    base.update(values)
    return base


def test_a_ladder_turns_day_thresholds_into_severities():
    assert signals.ladder([30, 14, 7, 1]) == [(30, "low"), (14, "medium"), (7, "high"), (1, "critical")]
    assert signals.ladder([60, 30, 7]) == [(60, "low"), (30, "medium"), (7, "high")]
    assert signals.ladder([]) == []


def test_a_ladder_sorts_and_deduplicates_what_it_is_given():
    assert signals.ladder([7, 30, 7, 1, 14, "x", -3]) == [(30, "low"), (14, "medium"),
                                                          (7, "high"), (1, "critical")]


def test_a_single_threshold_is_critical():
    assert signals.ladder([14]) == [(14, "critical")]


def test_step_picks_the_tightest_threshold_that_fits():
    ladder = signals.ladder([30, 14, 7, 1])
    assert signals.step(45, ladder) is None
    assert signals.step(30, ladder) == (30, "low")
    assert signals.step(20, ladder) == (30, "low")
    assert signals.step(6, ladder) == (7, "high")
    assert signals.step(0, ladder) == (1, "critical")
    assert signals.step(None, ladder) is None


def test_a_certificate_on_the_ladder_produces_one_signal_with_its_threshold():
    (signal,) = signals.certificate(certificate(days_left=20), NOW)
    assert signal["id"] == "certificate-expiry"
    assert signal["severity"] == "low"
    assert signal["threshold"] == 30
    assert signal["daysLeft"] == 20
    assert signal["subject"] == "shop.example.test"
    assert signal["check"] == "tls"


def test_a_certificate_below_seven_days_is_high_and_below_one_is_critical():
    assert signals.certificate(certificate(days_left=6), NOW)[0]["severity"] == "high"
    assert signals.certificate(certificate(days_left=1), NOW)[0]["severity"] == "critical"
    assert signals.certificate(certificate(days_left=31), NOW) == []


def test_an_expired_certificate_is_critical_whatever_the_ladder():
    (signal,) = signals.certificate(certificate(days_left=-3, not_after="2026-11-28"), NOW)
    assert signal["id"] == "certificate-expired"
    assert signal["severity"] == "critical"
    assert "3 day(s) ago" in signal["detail"]


def test_a_healthy_certificate_produces_no_signal():
    assert signals.certificate(certificate(days_left=90), NOW) == []


def test_a_weak_key_and_an_untrusted_chain_are_reported_separately():
    produced = signals.certificate(certificate(days_left=90, bits=1024, verified=False), NOW)
    assert [signal["id"] for signal in produced] == ["certificate-weak-key", "certificate-untrusted"]
    assert [signal["severity"] for signal in produced] == ["high", "high"]


def test_a_result_that_is_unavailable_is_not_a_signal():
    assert signals.certificate({"available": False, "reason": "no certificate"}, NOW) == []
    assert signals.certificate({"error": "handshake failed"}, NOW) == []


def test_a_registration_uses_the_sixty_thirty_seven_ladder():
    assert signals.registration(registration(expires="2027-04-02"), NOW) == []
    (signal,) = signals.registration(registration(expires="2027-01-20"), NOW)
    assert (signal["id"], signal["severity"], signal["threshold"]) == ("registration-expiry", "low", 60)
    assert signals.registration(registration(expires="2026-12-20"), NOW)[0]["severity"] == "medium"
    assert signals.registration(registration(expires="2026-12-05"), NOW)[0]["severity"] == "high"


def test_an_expired_registration_is_critical():
    (signal,) = signals.registration(registration(expires="2026-11-20"), NOW)
    assert signal["id"] == "registration-expired"
    assert signal["severity"] == "critical"


def test_a_domain_without_a_transfer_lock_is_reported():
    (signal,) = signals.registration(
        registration(expires="2027-04-02", status=["active"], transferLocked=False), NOW)
    assert signal["id"] == "registration-unlocked"
    assert signal["severity"] == "medium"
    assert signals.registration(registration(expires="2027-04-02"), NOW) == []


def test_a_suspended_status_is_high():
    produced = signals.registration(registration(expires="2027-04-02", status=["clientHold"],
                                                 transferLocked=False), NOW)
    assert [signal["id"] for signal in produced] == ["registration-unlocked", "registration-status"]
    assert produced[-1]["severity"] == "high"


def test_a_status_change_is_reported_against_the_previous_record():
    previous = {"registration": {"status": ["active", "clienttransferprohibited"]}}
    current = registration(expires="2027-04-02", status=["active", "clienttransferprohibited", "clientHold"])
    produced = signals.registration(current, NOW, previous=previous)
    assert [signal["id"] for signal in produced] == ["registration-status", "registration-status-change"]
    assert produced[-1]["appeared"] == ["clienthold"]


def test_a_record_that_could_not_be_read_is_not_a_signal():
    assert signals.registration({"host": "a.test", "error": "no RDAP service"}, NOW) == []


def test_evaluate_reads_both_checks_and_sorts_by_severity():
    results = {"ssl_san": certificate(days_left=6),
               "registration": registration(expires="2026-12-05")}
    produced = signals.evaluate({"host": "shop.example.test"}, results, NOW)
    assert [signal["id"] for signal in produced] == ["certificate-expiry", "registration-expiry"]
    assert all(signal["severity"] == "high" for signal in produced)


def test_evaluate_honours_the_portfolio_warn_days_for_that_domain():
    domain = {"host": "shop.example.test", "checks": {"tls": {"warnDays": [10, 3]}}}
    (signal,) = signals.evaluate(domain, {"ssl_san": certificate(days_left=9)}, NOW)
    assert (signal["severity"], signal["threshold"]) == ("low", 10)
    (signal,) = signals.evaluate(domain, {"ssl_san": certificate(days_left=2)}, NOW)
    assert signal["severity"] == "critical"


def test_evaluate_ignores_a_check_that_did_not_run():
    assert signals.evaluate({"host": "a.test"}, {}, NOW) == []
    assert signals.evaluate({"host": "a.test"}, {"ssl_san": None}, NOW) == []


def test_events_use_the_monitor_vocabulary():
    produced = signals.events([
        {"id": "certificate-expired", "subject": "a.test", "severity": "critical",
         "title": "The certificate has expired", "detail": "Expired yesterday."},
        {"id": "registration-expiry", "subject": "a.test", "severity": "high",
         "title": "The domain registration expires in 5 day(s)", "detail": "Renew."},
        {"id": "registration-expiry", "subject": "b.test", "severity": "low",
         "title": "The domain registration expires in 50 day(s)", "detail": "Renew soon."},
    ], NOW, "a.test")
    assert [event["kind"] for event in produced] == ["critical", "warning", "info"]
    assert produced[0]["signal"] == "certificate-expired|a.test"
    assert produced[0]["at"] == int(NOW)
    assert produced[1]["message"].startswith("The domain registration expires in 5 day(s).")


def test_recovered_reports_only_the_signals_that_are_gone():
    old = [{"id": "certificate-expiry", "subject": "a.test", "title": "The certificate expires in 6 day(s)"},
           {"id": "registration-unlocked", "subject": "a.test", "title": "The domain has no transfer lock"}]
    new = [{"id": "certificate-expiry", "subject": "a.test", "title": "The certificate expires in 5 day(s)"}]
    produced = signals.recovered(old, new, NOW, "a.test")
    assert [event["signal"] for event in produced] == ["registration-unlocked|a.test"]
    assert produced[0]["kind"] == "recovered"
    assert produced[0]["target"] == "a.test"


def test_a_signature_is_stable_across_runs():
    signal = {"id": "certificate-expiry", "subject": "a.test", "daysLeft": 6}
    assert signals.signature(signal) == signals.signature(dict(signal)) == "certificate-expiry|a.test"
