"""The RDAP transport: bootstrap, allowlist, parsing and the WHOIS fallback."""
from __future__ import annotations

import json

import pytest

from websec.net import rdap
from websec.net.whois import WhoisResult

BOOTSTRAP = {
    "version": "1.0",
    "services": [
        [["com", "net"], ["https://rdap.verisign.com/com/v1/", "http://fallback.example/"]],
        [["co.uk"], ["https://rdap.nominet.uk/uk/"]],
        [["test"], ["https://rdap.registry.test/rdap/"]],
    ],
}


class FakeTransport:
    """Answers from a table keyed by URL; records every call."""

    def __init__(self, answers=None, default_status=404):
        self.answers = dict(answers or {})
        self.default_status = default_status
        self.calls = []

    def __call__(self, method, url, headers):
        self.calls.append((method, url, dict(headers)))
        answer = self.answers.get(url)
        if answer is None:
            return rdap.Response(status=self.default_status, url=url, body=b"{}")
        if isinstance(answer, rdap.Response):
            return answer
        return rdap.Response(status=200, url=url, body=json.dumps(answer).encode("utf-8"))


def client(transport, services=BOOTSTRAP):
    return rdap.RdapClient(transport=transport, services=rdap.bootstrap(services),
                           clock=lambda: 1000.0, sleep=lambda _seconds: None)


def domain_object(**values):
    base = {
        "objectClassName": "domain",
        "ldhName": "shop.example.test",
        "status": ["active", "clientTransferProhibited"],
        "events": [
            {"eventAction": "registration", "eventDate": "2019-04-02T10:11:12Z"},
            {"eventAction": "expiration", "eventDate": "2027-04-02T10:11:12Z"},
            {"eventAction": "last changed", "eventDate": "2026-01-05T00:00:00Z"},
        ],
        "entities": [
            {"roles": ["registrar"], "vcardArray": ["vcard", [["fn", {}, "text", "Example Registrar"]]]},
            {"roles": ["registrant"], "vcardArray": ["vcard", [["fn", {}, "text", "Nobody"]]]},
        ],
        "nameservers": [{"ldhName": "NS1.Example.test"}, {"ldhName": "ns1.example.test"},
                        {"ldhName": "ns2.example.test"}],
        "secureDNS": {"delegationSigned": True},
    }
    base.update(values)
    return base


def test_bootstrap_maps_a_tld_to_an_https_base():
    services = rdap.bootstrap(BOOTSTRAP)
    assert services["com"] == "https://rdap.verisign.com/com/v1/"
    assert services["co.uk"] == "https://rdap.nominet.uk/uk/"
    assert services["test"] == "https://rdap.registry.test/rdap/"


def test_bootstrap_skips_a_service_without_https():
    services = rdap.bootstrap({"services": [[["bad"], ["http://rdap.example/", "/relative"]]]})
    assert services == {}


def test_bootstrap_refuses_a_document_that_is_not_json():
    with pytest.raises(rdap.RdapError):
        rdap.bootstrap("{not json")
    with pytest.raises(rdap.RdapError):
        rdap.bootstrap({"services": "nope"})


def test_registry_hosts_carries_iana_and_every_registry():
    allowed = rdap.registry_hosts(rdap.bootstrap(BOOTSTRAP))
    assert "data.iana.org" in allowed
    assert "rdap.verisign.com" in allowed
    assert "rdap.nominet.uk" in allowed
    assert all("bootstrap" in reason or "registry" in reason for reason in allowed.values())


@pytest.mark.parametrize("url", [
    "http://rdap.verisign.com/com/v1/domain/example.com",
    "https://user:secret@rdap.verisign.com/com/v1/domain/example.com",
    "https://rdap.verisign.com:8443/com/v1/domain/example.com",
    "https://192.0.2.10/domain/example.com",
    "https://evil.example/domain/example.com",
])
def test_check_url_refuses_anything_off_the_allowlist(url):
    with pytest.raises(rdap.RdapError):
        rdap.check_url(url, rdap.registry_hosts(rdap.bootstrap(BOOTSTRAP)))


def test_check_url_accepts_an_allowlisted_registry():
    allowed = rdap.registry_hosts(rdap.bootstrap(BOOTSTRAP))
    assert rdap.check_url("https://rdap.nominet.uk/uk/domain/example.co.uk", allowed) == "rdap.nominet.uk"


def test_lookup_asks_the_registry_bootstrap_url_and_parses_the_facts():
    transport = FakeTransport({"https://rdap.registry.test/rdap/domain/shop.example.test": domain_object()})
    record = client(transport).lookup("shop.example.test")
    assert transport.calls[-1][1] == "https://rdap.registry.test/rdap/domain/shop.example.test"
    assert record.source == "rdap"
    assert record.registrar == "Example Registrar"
    assert record.expires_at == "2027-04-02"
    assert record.registered_at == "2019-04-02"
    assert record.updated_at == "2026-01-05"
    assert record.status == ("active", "clienttransferprohibited")
    assert record.nameservers == ("ns1.example.test", "ns2.example.test")
    assert record.dnssec is True
    assert record.ok


def test_lookup_uses_the_longest_matching_tld():
    transport = FakeTransport({"https://rdap.nominet.uk/uk/domain/shop.example.co.uk": domain_object()})
    record = client(transport).lookup("shop.example.co.uk")
    assert record.base == "https://rdap.nominet.uk/uk/"
    assert transport.calls[-1][1].startswith("https://rdap.nominet.uk/uk/domain/")


def test_lookup_reports_a_registry_without_a_record():
    transport = FakeTransport({}, default_status=404)
    record = client(transport).lookup("missing.example.test")
    assert not record.ok
    assert "no record" in record.error


def test_lookup_gives_up_on_a_server_error_with_a_reason():
    transport = FakeTransport({}, default_status=503)
    with pytest.raises(rdap.RdapError) as caught:
        client(transport).lookup("shop.example.test")
    assert "503" in caught.value.reason
    assert len(transport.calls) >= 2


def test_a_redirect_off_the_registry_is_refused():
    url = "https://rdap.registry.test/rdap/domain/shop.example.test"
    transport = FakeTransport({url: rdap.Response(status=200, url="https://evil.example/x",
                                                  body=json.dumps(domain_object()).encode())})
    with pytest.raises(rdap.RdapError):
        client(transport).lookup("shop.example.test")


def test_an_oversized_answer_is_refused():
    url = "https://rdap.registry.test/rdap/domain/shop.example.test"
    huge = json.dumps({"status": ["x" * (rdap.MAX_BYTES + 10)]}).encode()
    transport = FakeTransport({url: rdap.Response(status=200, url=url, body=huge)})
    small = rdap.RdapClient(transport=transport, services=rdap.bootstrap(BOOTSTRAP),
                            max_bytes=4096, sleep=lambda _s: None)
    with pytest.raises(rdap.RdapError):
        small.lookup("shop.example.test")


def test_an_object_without_facts_is_an_error_not_a_blank_record():
    transport = FakeTransport({"https://rdap.registry.test/rdap/domain/shop.example.test": {"ldhName": "x"}})
    record = client(transport).lookup("shop.example.test")
    assert not record.ok
    assert "no registration facts" in record.error


def test_transfer_lock_and_bad_status_are_read_from_the_status_list():
    locked = rdap.parse_registration({"status": ["clientTransferProhibited"]}, "a.test")
    assert locked.transfer_locked and not locked.bad_status
    open_domain = rdap.parse_registration({"status": ["active"]}, "a.test")
    assert not open_domain.transfer_locked
    held = rdap.parse_registration({"status": ["clientHold"]}, "a.test")
    assert held.bad_status == ("clienthold",)


def test_days_left_counts_whole_days_against_the_injected_clock():
    record = rdap.Registration(host="a.test", expires_at="2026-12-09")
    # 2026-12-01T00:00:00Z
    assert record.days_left(1_796_083_200.0) == 8


def test_whois_fallback_parses_the_registry_answer():
    fields = {"registrar": ["Example Registrar"], "registry expiry date": ["02-Apr-2027"],
              "status": ["clientTransferProhibited https://icann.org/epp"],
              "name server": ["NS1.EXAMPLE.TEST", "ns2.example.test"]}
    result = WhoisResult(host="shop.example.test", server="whois.registry.test",
                         raw="", fields=fields)
    record = rdap.parse_whois(result, "shop.example.test")
    assert record.source == "whois"
    assert record.registrar == "Example Registrar"
    assert record.expires_at == "2027-04-02"
    assert record.transfer_locked
    assert record.nameservers == ("ns1.example.test", "ns2.example.test")


def test_registration_falls_back_to_whois_when_rdap_fails():
    class Failing:
        def lookup(self, host):
            raise rdap.RdapError("the registry has no RDAP service")

    result = WhoisResult(host="shop.example.test", fields={"registry expiry date": ["2027-04-02"]})
    record = rdap.registration("shop.example.test", client=Failing(), whois=lambda host, timeout=8.0: result)
    assert record.source == "whois"
    assert record.expires_at == "2027-04-02"


def test_registration_says_so_when_neither_answers():
    class Failing:
        def lookup(self, host):
            raise rdap.RdapError("the registry has no RDAP service")

    empty = WhoisResult(host="shop.example.test", fields={})
    record = rdap.registration("shop.example.test", client=Failing(), whois=lambda host, timeout=8.0: empty)
    assert not record.ok
    assert "no RDAP service" in record.error


def test_an_address_has_no_registration():
    with pytest.raises(rdap.RdapError):
        client(FakeTransport()).base_for("192.0.2.10")


def test_the_request_list_keeps_no_query_string():
    transport = FakeTransport({"https://rdap.registry.test/rdap/domain/shop.example.test": domain_object()})
    endpoint = client(transport)
    endpoint.lookup("shop.example.test")
    assert endpoint.requests == [{"host": "rdap.registry.test", "path": "/rdap/domain/shop.example.test"}]
