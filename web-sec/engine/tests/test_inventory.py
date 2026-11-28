"""The stack inventory schema: validation, de-duplication and report extraction."""
from __future__ import annotations

import pytest

from websec.inventory import (InventoryError, MAX_COMPONENTS, clean_cpe, clean_purl, component_key,
                              from_report, merge, product_for, split_cpe, split_purl,
                              validate_component)


def test_detected_component_is_normalised():
    entry = validate_component({"name": "Nginx", "version": "1.24.0", "source": "web_technologies",
                                "evidence": "server: nginx/1.24.0"}, "detected")
    assert entry["product"] == "nginx"
    assert entry["name"] == "Nginx"
    assert entry["vendor"] == "nginx"
    assert entry["kind"] == "server"
    assert entry["source"] == "web_technologies"
    assert entry["cpe"] == "" and entry["purl"] == ""


def test_declared_component_keeps_cpe_and_purl():
    entry = validate_component({"name": "log4j", "version": "2.13.0", "kind": "library",
                                "cpe": "cpe:2.3:a:apache:log4j:2.13.0:*:*:*:*:*:*:*",
                                "purl": "pkg:maven/org.apache.logging.log4j/log4j-core@2.13.0",
                                "source": "declared"}, "declared")
    assert entry["product"] == "log4j"
    assert entry["cpe"].startswith("cpe:2.3:a:apache:log4j")
    assert entry["purl"].startswith("pkg:maven/")


def test_known_product_maps_to_its_vendor_and_kind():
    assert product_for("WordPress") == ("wordpress", "wordpress", "cms")
    assert product_for("Apache") == ("apache_httpd", "apache", "server")
    assert product_for("jQuery") == ("jquery", "jquery", "library")
    product, vendor, kind = product_for("Some Appliance")
    assert (product, vendor, kind) == ("some-appliance", "", "service")


@pytest.mark.parametrize("raw, message", [
    ({"name": "nginx", "kind": "toaster", "source": "headers"}, "kind"),
    ({"name": "nginx", "version": "1.2 3", "source": "headers"}, "not a plain version"),
    ({"name": "nginx", "version": "x" * 80, "source": "headers"}, "not a plain version"),
    ({"name": "", "source": "headers"}, "needs a product"),
    ({"name": "nginx", "source": "elsewhere"}, "source must be one of"),
    ({"name": "nginx", "source": "headers", "cpe": "cpe:2.3:a:nginx:nginx:1.24.0:*:*:*:*:*:*:*"},
     "belong to declared"),
    ({"name": "nginx", "source": "headers", "colour": "blue"}, "unknown field"),
])
def test_detected_component_refuses_bad_input(raw, message):
    with pytest.raises(InventoryError) as refused:
        validate_component(raw, "detected")
    assert message in str(refused.value)


def test_layer_rules():
    with pytest.raises(InventoryError):
        validate_component({"name": "redis", "version": "7.0.0", "source": "headers"}, "declared")
    with pytest.raises(InventoryError):
        validate_component({"name": "redis", "source": "declared"}, "declared")
    with pytest.raises(InventoryError):
        validate_component({"name": "redis", "version": "7.0.0", "source": "declared"}, "detected")


def test_cpe_and_purl_validation():
    with pytest.raises(InventoryError):
        clean_cpe("cpe:/a:nginx:nginx:1.24.0")
    with pytest.raises(InventoryError):
        clean_cpe("nginx 1.24.0")
    with pytest.raises(InventoryError):
        clean_purl("https://example.test/package.tgz")
    assert clean_cpe("") == "" and clean_purl("") == ""


def test_split_cpe_and_purl():
    parts = split_cpe("cpe:2.3:a:apache:http_server:2.4.52:*:*:*:*:*:*:*")
    assert parts["vendor"] == "apache"
    assert parts["product"] == "http_server"
    assert parts["version"] == "2.4.52"
    escaped = split_cpe("cpe:2.3:a:acme\\:labs:widget\\:pro:1.0:*:*:*:*:*:*:*")
    assert escaped["vendor"] == "acme:labs"
    assert escaped["product"] == "widget:pro"
    purl = split_purl("pkg:maven/org.apache.logging.log4j/log4j-core@2.13.0?type=jar")
    assert purl["type"] == "maven"
    assert purl["namespace"] == "org.apache.logging.log4j"
    assert purl["name"] == "log4j-core"
    assert purl["version"] == "2.13.0"
    assert purl["qualifiers"] == "type=jar"
    assert split_purl("not-a-purl") == {}


def test_merge_dedupes_and_keeps_the_better_evidence():
    entries = merge([
        {"name": "Nginx", "version": "1.24.0", "source": "headers", "evidence": "nginx/1.24.0"},
        {"name": "Nginx", "version": "1.24.0", "source": "web_technologies",
         "evidence": "server: nginx/1.24.0 (Ubuntu)"},
        {"name": "PHP", "version": "8.2.1", "source": "headers", "evidence": "x-powered-by: PHP/8.2.1"},
    ], "detected")
    assert [entry["product"] for entry in entries] == ["nginx", "php"]
    assert entries[0]["evidence"] == "server: nginx/1.24.0 (Ubuntu)"
    assert component_key(entries[0]) == ("nginx", "1.24.0", "server")


def test_merge_is_bounded():
    entries = merge([{"name": f"tool-{index}", "version": "1.0.0", "source": "headers"}
                     for index in range(MAX_COMPONENTS + 25)], "detected")
    assert len(entries) == MAX_COMPONENTS


def _report():
    return {
        "target": "example.test",
        "generated_at": "2026-12-01T10:00:00+00:00",
        "modules": [
            {"id": "web_technologies", "status": "ok", "data": {
                "entries": [
                    {"name": "Nginx", "kind": "server", "evidence": "server: nginx/1.24.0"},
                    {"name": "WordPress", "kind": "cms", "evidence": "wp-content/"},
                    {"name": "Cloudflare", "kind": "cdn", "evidence": "cf-ray: 8f"},
                ],
                "server": "nginx/1.24.0 (Ubuntu)",
                "powered_by": "PHP/8.2.1",
                "generator": "WordPress 6.5.2",
            }},
            {"id": "js_library_vulns", "status": "ok", "data": {
                "libraries": [{"library": "jQuery", "version": "3.4.1", "fixed": "3.5.0",
                               "reference": "CVE-2020-11022", "severity": "medium"}],
            }},
            {"id": "ssl_san", "status": "ok", "data": {"name_count": 2}},
            {"id": "tls_health", "status": "error", "error": "timeout", "data": {}},
        ],
    }


def test_from_report_reads_the_stack_modules():
    entries = from_report(_report())
    products = {entry["product"]: entry for entry in entries}
    assert products["nginx"]["version"] == "1.24.0"
    assert products["nginx"]["source"] == "web_technologies"
    assert products["php"]["version"] == "8.2.1"
    assert products["php"]["kind"] == "language"
    assert products["wordpress"]["kind"] == "cms"
    assert products["jquery"]["version"] == "3.4.1"
    assert products["jquery"]["kind"] == "library"
    assert products["cloudflare"]["version"] == ""
    assert all(entry["at"] == "2026-12-01T10:00:00+00:00" for entry in entries)
    # a module that errored contributes nothing
    assert "tls" not in " ".join(entry["product"] for entry in entries)


def test_from_report_keeps_a_generator_entry():
    entries = from_report(_report())
    wordpress = [entry for entry in entries if entry["product"] == "wordpress"]
    assert len(wordpress) == 1
    assert wordpress[0]["kind"] == "cms"


def test_from_report_of_an_empty_document_is_empty():
    assert from_report({}) == []
    assert from_report({"modules": [{"id": "web_technologies", "status": "skipped", "data": {}}]}) == []
