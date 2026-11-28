"""Ownership proof: a TXT record or a /.well-known/ file, with fakes only."""
from __future__ import annotations

import pytest

from websec import portfolio, verify
from websec.net.http import Response

HOST = "shop.example.test"
VALUE = "oslab-websec-k7Qp2vR9xT4mB8nL1sW6yZ3d"


class FakeResolver:
    def __init__(self, answer=None, error=None):
        self.answer = answer or {}
        self.error = error
        self.asked = []

    def query(self, name, rtype="A"):
        self.asked.append((name, rtype))
        if self.error:
            raise self.error
        return self.answer


class FakeHttp:
    def __init__(self, response=None):
        self.response = response
        self.asked = []

    def get(self, url, **kwargs):
        self.asked.append(url)
        return self.response


def txt(*values):
    return {"rcode": 0, "answers": [{"name": f"_oslab-websec.{HOST}", "type": "TXT", "value": value}
                                    for value in values]}


def test_a_proof_names_the_location_and_a_value_to_publish():
    dns = verify.proof(HOST)
    assert dns["method"] == "dns-txt"
    assert dns["location"] == f"TXT _oslab-websec.{HOST}"
    assert 8 <= len(dns["value"]) <= 128
    assert "portfolio verify" in dns["instruction"]
    well = verify.proof(HOST, "well-known")
    assert well["location"] == f"https://{HOST}/.well-known/oslab-websec.txt"


def test_an_unknown_method_is_refused():
    with pytest.raises(portfolio.PortfolioError):
        verify.proof(HOST, "email")


def test_the_txt_record_that_carries_the_value_proves_the_domain():
    resolver = FakeResolver(txt(VALUE))
    result = verify.dns(HOST, VALUE, resolver)
    assert result["verified"] is True
    assert resolver.asked == [(f"_oslab-websec.{HOST}", "TXT")]
    assert result["location"].startswith("TXT ")


def test_a_quoted_txt_record_still_counts():
    assert verify.dns(HOST, VALUE, FakeResolver(txt(f'"{VALUE}"')))["verified"] is True


def test_another_value_does_not_prove_anything():
    result = verify.dns(HOST, VALUE, FakeResolver(txt("not-the-value")))
    assert result["verified"] is False
    assert "not-the-value" in result["found"]
    assert "carries the value" in result["reason"]


def test_an_empty_answer_is_a_result_not_a_crash():
    result = verify.dns(HOST, VALUE, FakeResolver({"rcode": 0, "answers": []}))
    assert result["verified"] is False
    assert result["reason"]


def test_a_refused_lookup_says_why():
    assert "rcode 3" in verify.dns(HOST, VALUE, FakeResolver({"rcode": 3}))["reason"]
    assert "lookup failed" in verify.dns(HOST, VALUE, FakeResolver(error=OSError("no route")))["reason"]


def test_without_a_value_there_is_nothing_to_check():
    assert verify.dns(HOST, "", FakeResolver(txt(VALUE)))["verified"] is False
    assert verify.well_known(HOST, "")["verified"] is False


def test_the_well_known_file_proves_the_domain():
    http = FakeHttp(Response(url=f"https://{HOST}/.well-known/oslab-websec.txt", status=200,
                             body=VALUE.encode("utf-8")))
    result = verify.well_known(HOST, VALUE, http)
    assert result["verified"] is True
    assert http.asked == [f"https://{HOST}/.well-known/oslab-websec.txt"]


def test_a_missing_or_wrong_well_known_file_is_reported():
    missing = verify.well_known(HOST, VALUE, FakeHttp(Response(url="", status=404)))
    assert missing["verified"] is False and "HTTP 404" in missing["reason"]
    wrong = verify.well_known(HOST, VALUE, FakeHttp(
        Response(url="", status=200, body=b"something else")))
    assert wrong["verified"] is False and "does not carry the value" in wrong["reason"]
    failed = verify.well_known(HOST, VALUE, FakeHttp(Response(url="", error="tls refused")))
    assert failed["verified"] is False and "tls refused" in failed["reason"]


def test_verify_stores_the_proof_on_the_domain(tmp_path):
    root = str(tmp_path)
    portfolio.add({"host": HOST}, root=root, guard=_allow_all())
    result = verify.verify(HOST, VALUE, root=root, resolver=FakeResolver(txt(VALUE)))
    assert result["verified"] is True
    stored = portfolio.get(HOST, root)
    assert stored["verified"]["method"] == "dns-txt"
    assert stored["verified"]["value"] == VALUE
    assert stored["activeAuthorized"] is False


def test_a_failed_check_leaves_the_domain_unverified(tmp_path):
    root = str(tmp_path)
    portfolio.add({"host": HOST}, root=root, guard=_allow_all())
    result = verify.verify(HOST, VALUE, root=root, resolver=FakeResolver(txt("other")))
    assert result["verified"] is False
    assert portfolio.get(HOST, root)["verified"] is None


def test_active_still_needs_a_verification():
    record = {"verified": None, "activeAuthorized": False, "checks": {"ports": {"enabled": True}}}
    assert portfolio.intrusive_for(record) == ()


def _allow_all():
    class AllowAll:
        def check(self, kind, host):
            return {"allowed": True, "target": host, "rule": "test", "reason": ""}

        def require(self, kind, host):
            return self.check(kind, host)

    return AllowAll()


def test_a_value_the_lab_did_not_issue_cannot_verify(tmp_path):
    root = str(tmp_path)
    portfolio.add({"host": HOST}, root=root, guard=_allow_all())
    with pytest.raises(portfolio.PortfolioError):
        verify.verify(HOST, "not-found-page", root=root, resolver=FakeResolver(txt("not-found-page")))
    assert portfolio.get(HOST, root)["verified"] is None


def test_a_damaged_store_is_never_rewritten(tmp_path):
    path = tmp_path / portfolio.STORE
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(portfolio.PortfolioError):
        portfolio.add({"host": HOST}, root=str(tmp_path), guard=_allow_all())
    assert path.read_text(encoding="utf-8") == "not json"
