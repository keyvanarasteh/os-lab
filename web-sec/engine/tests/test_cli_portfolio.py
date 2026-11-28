"""The portfolio CLI: list, add, update, remove, import, verify and record."""
from __future__ import annotations

import contextlib
import io
import json

import pytest

from websec import cli as websec_cli
from websec import portfolio
from websec.cli import main

HOST = "shop.example.test"


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class AllowAll:
    def check(self, kind, host):
        return {"allowed": True, "target": host, "rule": "test", "reason": ""}

    def require(self, kind, host):
        return self.check(kind, host)


class Refusing:
    def check(self, kind, host):
        return {"allowed": False, "target": host, "rule": "", "reason": "not in scope.json"}


@pytest.fixture()
def storage(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBSEC_STORAGE", str(tmp_path / "storage"))
    monkeypatch.setattr(websec_cli, "_scope_guard", lambda: AllowAll())
    return tmp_path / "storage"


def test_add_then_list_shows_the_domain(storage):
    code, out, _ = run(["portfolio", "add", HOST, "--label", "Shop", "--tags", "ecommerce,eu"])
    assert code == 0, out
    code, out, _ = run(["portfolio", "list", "--json"])
    payload = json.loads(out)
    assert code == 0
    assert payload["count"] == 1
    assert payload["domains"][0]["host"] == HOST
    assert payload["domains"][0]["label"] == "Shop"
    assert payload["domains"][0]["tags"] == ["ecommerce", "eu"]
    assert payload["domains"][0]["activeAuthorized"] is False


def test_a_domain_outside_the_scope_is_refused(storage, monkeypatch):
    monkeypatch.setattr(websec_cli, "_scope_guard", lambda: Refusing())
    code, _, err = run(["portfolio", "add", HOST])
    assert code == 2
    assert "not covered by scope.json" in err


def test_update_and_remove(storage):
    run(["portfolio", "add", HOST])
    code, out, _ = run(["portfolio", "update", HOST, "--environment", "staging", "--json"])
    assert code == 0, out
    assert json.loads(out)["domain"]["environment"] == "staging"
    code, out, _ = run(["portfolio", "remove", HOST, "--json"])
    assert code == 0
    assert json.loads(out)["removed"] == HOST
    code, _, err = run(["portfolio", "show", HOST])
    assert code == 2 and "not in the portfolio" in err


def test_import_from_a_csv_merges_and_reports_refusals(storage, tmp_path):
    csv_path = tmp_path / "domains.csv"
    csv_path.write_text("host,label,environment,tags\n"
                        f"{HOST},Shop,production,eu|retail\n"
                        "api.example.test,API,production,\n", encoding="utf-8")
    code, out, _ = run(["portfolio", "import", "--from", "csv", "--file", str(csv_path), "--json"])
    assert code == 0, out
    assert json.loads(out)["added"] == 2
    assert len(portfolio.list_domains()) == 2
    code, out, _ = run(["portfolio", "import", "--from", "csv", "--file", str(csv_path), "--json"])
    assert json.loads(out)["merged"] == 2


def test_verify_without_check_only_prints_the_proof(storage):
    run(["portfolio", "add", HOST])
    code, out, _ = run(["portfolio", "verify", HOST, "--json"])
    assert code == 0
    proof = json.loads(out)["proof"]
    assert proof["location"] == f"TXT _oslab-websec.{HOST}"
    assert proof["value"]
    assert portfolio.get(HOST)["verified"] is None


def test_verify_check_needs_the_published_value(storage):
    run(["portfolio", "add", HOST])
    code, _, err = run(["portfolio", "verify", HOST, "--check"])
    assert code == 2
    assert "--value" in err


def test_record_reads_a_report_into_the_detected_stack(storage, tmp_path):
    run(["portfolio", "add", HOST])
    report = {
        "generated_at": "2026-12-01T00:00:00+00:00",
        "modules": [{"id": "web_technologies", "status": "ok",
                     "data": {"server": "nginx/1.24.0",
                              "entries": [{"name": "Nginx", "kind": "server",
                                           "evidence": "server: nginx/1.24.0"}]}}],
    }
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    code, out, _ = run(["portfolio", "record", HOST, "--report", str(path), "--json"])
    assert code == 0, out
    assert json.loads(out)["components"] >= 1
    detected = portfolio.get(HOST)["stack"]["detected"]
    assert any(entry["product"] == "nginx" and entry["version"] == "1.24.0" for entry in detected)
    assert portfolio.get(HOST)["stack"]["declared"] == []


def test_record_without_a_report_is_refused(storage):
    run(["portfolio", "add", HOST])
    code, _, err = run(["portfolio", "record", HOST])
    assert code == 2
    assert "--report" in err


def test_the_portfolio_file_is_private(storage):
    run(["portfolio", "add", HOST])
    path = portfolio.default_path()
    assert oct(portfolio.os.stat(path).st_mode)[-3:] == "600"


def test_active_needs_a_verified_domain(storage):
    run(["portfolio", "add", HOST])
    code, _, err = run(["portfolio", "active", HOST, "--on"])
    assert code == 2 and "verify the domain" in err
    portfolio.mark_verified(HOST, "dns-txt", "k7Qp2vR9xT4mB8nL1sW6yZ3d")
    code, out, _ = run(["portfolio", "active", HOST, "--on", "--json"])
    assert code == 0, out
    assert json.loads(out)["domain"]["activeAuthorized"] is True
    # Passive by default: authorization alone runs nothing until a check is enabled.
    assert portfolio.intrusive_for(portfolio.get(HOST)) == ()
    portfolio.update(HOST, {"checks": {"ports": {"enabled": True}}})
    assert portfolio.intrusive_for(portfolio.get(HOST)) == ("ports",)
    code, out, _ = run(["portfolio", "active", HOST, "--off", "--json"])
    assert json.loads(out)["domain"]["activeAuthorized"] is False


def test_active_needs_one_of_on_or_off(storage):
    run(["portfolio", "add", HOST])
    code, _, err = run(["portfolio", "active", HOST])
    assert code == 2 and "--on or --off" in err


def test_unverify_withdraws_the_proof_and_intrusive_access(storage):
    run(["portfolio", "add", HOST])
    portfolio.mark_verified(HOST, "dns-txt", "oslab-websec-k7Qp2vR9xT4mB8nL")
    run(["portfolio", "active", HOST, "--on"])
    assert portfolio.get(HOST)["verified"] and portfolio.get(HOST)["activeAuthorized"]
    code, out, _ = run(["portfolio", "unverify", HOST, "--json"])
    assert code == 0, out
    domain = json.loads(out)["domain"]
    assert domain["verified"] is None and domain["activeAuthorized"] is False
    assert portfolio.get(HOST)["verified"] is None
    code, _, err = run(["portfolio", "unverify"])
    assert code == 2 and "unverify needs a host" in err


def test_status_reports_each_domain_with_what_the_schedule_knows(storage):
    from websec import schedule
    run(["portfolio", "add", HOST])
    schedule.save(schedule.record_run({}, HOST, ["tls"], 1_795_000_000.0, grade="A",
                                      signals=[{"id": "certificate-expiry", "check": "tls", "kind": "expiry",
                                                "severity": "medium", "subject": HOST,
                                                "title": "The certificate expires in 12 day(s)", "detail": "",
                                                "evidence": "2026-12-10", "at": 1_795_000_000, "daysLeft": 12}]))
    code, out, _ = run(["portfolio", "status", "--json"])
    assert code == 0, out
    payload = json.loads(out)
    assert payload["count"] == 1 and payload["scheduleError"] == ""
    summary = payload["domains"][0]["summary"]
    assert summary["grade"] == "A"
    assert summary["certificate"]["daysLeft"] == 12
    assert summary["lastRun"] == 1_795_000_000
    code, out, _ = run(["portfolio", "status"])
    assert "grade A" in out and "certificate 12d left" in out


def test_record_accepts_a_report_on_stdin(storage, monkeypatch):
    run(["portfolio", "add", HOST])
    document = {"generated_at": "2026-12-01T00:00:00+00:00",
                "modules": [{"id": "web_technologies", "status": "ok",
                             "data": {"server": "Apache/2.4.58"}}]}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(document)))
    code, out, _ = run(["portfolio", "record", HOST, "--report", "-", "--json"])
    assert code == 0, out
    assert json.loads(out)["components"] >= 1
    detected = portfolio.get(HOST)["stack"]["detected"]
    assert any(entry["product"] == "apache_httpd" and entry["version"] == "2.4.58"
               for entry in detected)
