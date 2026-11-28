"""The portfolio store: schema, scope coverage, verification and import."""
from __future__ import annotations

import json
import os
import stat

import pytest

from websec import inventory, portfolio
from websec.scope import AllowAll


class RefusingGuard:
    def __init__(self, allowed=()):
        self.allowed = set(allowed)

    def check(self, kind, host):
        if host in self.allowed:
            return {"allowed": True, "reason": "", "target": host, "rule": "test"}
        return {"allowed": False, "reason": "not in the declared scope", "target": host, "rule": ""}


def domain(host="shop.example.test", **values):
    base = {"host": host, "label": "Shop", "environment": "production"}
    base.update(values)
    return base


def test_defaults_are_passive():
    record = portfolio.validate_domain(domain())
    assert record["host"] == "shop.example.test"
    assert record["environment"] == "production"
    assert record["activeAuthorized"] is False
    assert record["verified"] is None
    assert record["stack"] == {"detected": [], "declared": []}
    assert record["checks"]["tls"] == {"enabled": True, "every": "daily",
                                       "warnDays": [30, 14, 7, 1]}
    assert record["checks"]["ports"]["enabled"] is False
    assert record["checks"]["exposed"]["enabled"] is False
    assert record["checks"]["protocols"]["enabled"] is False
    for check_id in portfolio.INTRUSIVE_CHECKS:
        assert record["checks"][check_id]["enabled"] is False


@pytest.mark.parametrize("values, message", [
    ({"environment": "moon"}, "environment"),
    ({"activeAuthorized": True}, "verified domain"),
    ({"verified": {"method": "dns-txt"}}, "value is required"),
    ({"verified": {"method": "carrier-pigeon", "value": "abcdefgh"}}, "method"),
    ({"verified": {"method": "dns-txt", "value": "short"}}, "8-128"),
    ({"checks": {"tls": {"every": "fortnightly"}}}, "every"),
    ({"checks": {"tls": {"warnDays": [0]}}}, "warnDays"),
    ({"stack": {"detected": [{"name": "nginx", "source": "headers", "cpe": "cpe:2.3:a:x:y:1:*:*:*:*:*:*:*"}]}},
     "declared"),
])
def test_schema_refusals(values, message):
    with pytest.raises(portfolio.PortfolioError) as refused:
        portfolio.validate_domain(domain(**values))
    assert message in str(refused.value)


def test_add_list_and_duplicate(tmp_path):
    root = str(tmp_path / "storage")
    record = portfolio.add(domain(), root, guard=RefusingGuard({"shop.example.test"}))
    assert record["label"] == "Shop"
    assert portfolio.list_domains(root)[0]["host"] == "shop.example.test"
    assert portfolio.get("SHOP.example.test", root)["host"] == "shop.example.test"
    with pytest.raises(portfolio.PortfolioError):
        portfolio.add(domain(), root, guard=AllowAll())
    assert stat.S_IMODE(os.stat(os.path.join(root, portfolio.STORE)).st_mode) == 0o600


def test_add_refuses_an_uncovered_domain(tmp_path):
    with pytest.raises(portfolio.PortfolioError) as refused:
        portfolio.add(domain(), str(tmp_path / "storage"), guard=RefusingGuard())
    assert "scope.json" in str(refused.value)
    assert "not in the declared scope" in str(refused.value)


def test_update_cannot_rename_and_removes(tmp_path):
    root = str(tmp_path / "storage")
    portfolio.add(domain(), root, guard=AllowAll())
    with pytest.raises(portfolio.PortfolioError):
        portfolio.update("shop.example.test", {"host": "other.example.test"}, root)
    updated = portfolio.update("shop.example.test", {"label": "Store", "tags": ["a", "a", "b"]}, root)
    assert updated["label"] == "Store"
    assert updated["tags"] == ["a", "b"]
    assert portfolio.remove("shop.example.test", root)["removed"] is True
    with pytest.raises(portfolio.PortfolioError):
        portfolio.remove("shop.example.test", root)


def test_intrusive_checks_need_verification(tmp_path):
    root = str(tmp_path / "storage")
    portfolio.add(domain(), root, guard=AllowAll())
    with pytest.raises(portfolio.PortfolioError):
        portfolio.set_active("shop.example.test", True, root)
    assert portfolio.intrusive_for(portfolio.get("shop.example.test", root)) == ()
    value = portfolio.verification_value()
    portfolio.mark_verified("shop.example.test", "dns-txt", value, root)
    record = portfolio.set_active("shop.example.test", True, root)
    assert record["activeAuthorized"] is True
    # the intrusive checks are still off, so nothing intrusive may run
    assert portfolio.intrusive_for(record) == ()
    portfolio.update("shop.example.test", {"checks": {"ports": {"enabled": True}}}, root)
    assert portfolio.intrusive_for(portfolio.get("shop.example.test", root)) == ("ports",)
    cleared = portfolio.clear_verification("shop.example.test", root)
    assert cleared["verified"] is None
    assert cleared["activeAuthorized"] is False


def test_verification_location_and_value():
    value = portfolio.verification_value()
    assert 8 <= len(value) <= 32
    record = portfolio.verification_record("shop.example.test", value)
    assert record["method"] == "dns-txt" and record["at"].endswith("Z")
    assert portfolio.verification_location("shop.example.test") == "TXT _oslab-websec.shop.example.test"
    assert portfolio.verification_location("shop.example.test", "well-known") == \
        "https://shop.example.test/.well-known/oslab-websec.txt"
    with pytest.raises(portfolio.PortfolioError):
        portfolio.verification_record("shop.example.test", "bad value!")


def test_import_merges_and_refuses(tmp_path):
    root = str(tmp_path / "storage")
    portfolio.add(domain(), root, guard=AllowAll())
    report = portfolio.import_domains([
        {"host": "shop.example.test", "label": "Store", "tags": ["ecommerce"]},
        {"host": "new.example.test", "label": "New"},
        {"host": "elsewhere.example.test"},
    ], root, guard=RefusingGuard({"shop.example.test", "new.example.test"}))
    assert report["merged"] == 1
    assert report["added"] == 1
    assert [entry["host"] for entry in report["refused"]] == ["elsewhere.example.test"]
    shop = portfolio.get("shop.example.test", root)
    # an import never overwrites the owner's label; it fills gaps and unions tags
    assert shop["label"] == "Shop"
    assert "ecommerce" in shop["tags"]


def test_from_csv_parses_the_documented_header():
    text = "host,label,environment,tags\nshop.example.test,Shop,production,ecommerce|eu\n" \
           "api.example.test,API,staging\n"
    rows = portfolio.from_csv(text)
    assert rows[0] == {"host": "shop.example.test", "label": "Shop", "environment": "production",
                       "tags": ["ecommerce", "eu"], "checks": {}}
    assert rows[1]["environment"] == "staging"
    with pytest.raises(portfolio.PortfolioError):
        portfolio.from_csv("name,label\nx,y\n")


def test_add_component_keeps_the_layers_apart(tmp_path):
    root = str(tmp_path / "storage")
    portfolio.add(domain(), root, guard=AllowAll())
    portfolio.add_component("shop.example.test",
                            {"name": "Nginx", "version": "1.24.0", "source": "web_technologies"},
                            "detected", root)
    portfolio.add_component("shop.example.test",
                            {"name": "log4j", "version": "2.13.0", "kind": "library",
                             "source": "declared",
                             "cpe": "cpe:2.3:a:apache:log4j:2.13.0:*:*:*:*:*:*:*"}, "declared", root)
    record = portfolio.get("shop.example.test", root)
    assert [entry["product"] for entry in record["stack"]["detected"]] == ["nginx"]
    assert [entry["product"] for entry in record["stack"]["declared"]] == ["log4j"]
    assert record["stack"]["declared"][0]["cpe"].startswith("cpe:2.3:a:apache:log4j")
    with pytest.raises(inventory.InventoryError):
        portfolio.add_component("shop.example.test", {"name": "redis"}, "declared", root)


def test_load_tolerates_a_bad_file(tmp_path):
    root = str(tmp_path / "storage")
    os.makedirs(root, mode=0o700, exist_ok=True)
    with open(os.path.join(root, portfolio.STORE), "w", encoding="utf-8") as handle:
        handle.write("{not json")
    loaded = portfolio.load(root)
    assert loaded["domains"] == []
    assert "unreadable" in loaded["configError"]


def test_load_keeps_unknown_top_level_keys(tmp_path):
    root = str(tmp_path / "storage")
    os.makedirs(root, mode=0o700, exist_ok=True)
    with open(os.path.join(root, portfolio.STORE), "w", encoding="utf-8") as handle:
        json.dump({"version": 2, "domains": [], "future": {"x": 1}}, handle)
    assert portfolio.load(root)["future"] == {"x": 1}
