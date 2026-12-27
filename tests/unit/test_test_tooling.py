"""Tests for the TESTS' OWN tooling (fault proxy, report builder).

If the proxy is buggy, fault tests could pass for the wrong reason. So the proxy gets tests too.
"""

from collections import Counter
from types import SimpleNamespace

import pytest

from support.fault_proxy import (
    ANY_REQUEST,
    FaultProxy,
    delay,
    drop_connection,
    parse_request_name,
    soap_fault,
)
from support.reporting import render_markdown, summarize, tier_of

pytestmark = pytest.mark.unit

SOAP_REQUEST = (
    b'<?xml version="1.0" encoding="UTF-8"?><soapenv:Envelope xmlns:soapenv="x"><soapenv:Body>'
    b'<PowerOnVM_Task xmlns="urn:vim25"><_this type="VirtualMachine">vm-1</_this>'
    b"</PowerOnVM_Task></soapenv:Body></soapenv:Envelope>"
)


# ------------------------------------------------------------------ fault proxy parsing
def test_request_name_is_read_from_a_soap_body():
    assert parse_request_name(SOAP_REQUEST) == "PowerOnVM_Task"


def test_request_name_of_non_soap_traffic_is_none():
    assert parse_request_name(b"GET /sdk/vimServiceVersions.xml") is None
    assert parse_request_name(b"") is None


def test_soap_fault_contains_the_fault_type_and_message():
    body = soap_fault("NoPermission", "denied", "<privilegeId>X</privilegeId>").decode()
    assert 'xsi:type="NoPermission"' in body
    assert "<faultstring>denied</faultstring>" in body
    assert "<privilegeId>X</privilegeId>" in body


# ------------------------------------------------------------------ fault proxy rules
@pytest.fixture
def idle_proxy(pki):
    """A proxy that is created but never started (we only test its rule bookkeeping)."""
    proxy = FaultProxy(
        "127.0.0.1", 1, cert_file=pki.server_cert, key_file=pki.server_key, upstream_ca=pki.ca_cert
    )
    yield proxy
    proxy._server.server_close()


def test_rule_applies_only_to_its_request(idle_proxy):
    idle_proxy.add_rule(drop_connection("PowerOnVM_Task"))
    assert idle_proxy._next_rule("PowerOffVM_Task") is None
    assert idle_proxy._next_rule("PowerOnVM_Task") is not None


def test_rule_is_used_up_after_its_times(idle_proxy):
    idle_proxy.add_rule(delay("Login", 0, times=2))
    assert idle_proxy._next_rule("Login") is not None
    assert idle_proxy._next_rule("Login") is not None
    assert idle_proxy._next_rule("Login") is None  # used up: traffic flows normally again


def test_rule_with_times_none_never_runs_out(idle_proxy):
    idle_proxy.add_rule(delay("Login", 0, times=None))
    assert all(idle_proxy._next_rule("Login") for _ in range(50))


def test_wildcard_rule_matches_every_request(idle_proxy):
    idle_proxy.add_rule(delay(ANY_REQUEST, 0, times=None))
    assert idle_proxy._next_rule("Anything") is not None
    assert idle_proxy._next_rule(None) is not None


# ------------------------------------------------------------------ report builder
def test_tier_comes_from_the_test_folder():
    assert tier_of("tests/contract/test_power.py::test_power_cycle") == "contract"
    assert tier_of("tests/faults/test_tls.py::test_x[param]") == "faults"
    assert tier_of("something/else.py::t") == "other"


def fake_report(nodeid, duration=0.1, longrepr=None):
    return SimpleNamespace(nodeid=nodeid, duration=duration, longrepr=longrepr)


def test_summary_counts_per_tier_and_collects_skip_reasons():
    stats = {
        "passed": [fake_report("tests/unit/a.py::t1"), fake_report("tests/contract/b.py::t2")],
        "failed": [fake_report("tests/contract/b.py::t3")],
        "skipped": [
            fake_report("tests/contract/c.py::t4", longrepr=("c.py", 1, "Skipped: vcsim gap: x")),
            fake_report("tests/contract/c.py::t5", longrepr=("c.py", 2, "Skipped: vcsim gap: x")),
        ],
        "warnings": [object()],
    }

    summary = summarize(stats)

    assert summary.per_tier["unit"] == Counter(passed=1)
    assert summary.per_tier["contract"] == Counter(passed=1, failed=1, skipped=2)
    assert summary.skip_reasons == Counter({"vcsim gap: x": 2})
    assert summary.warnings == 1


def test_markdown_report_mentions_every_tier_and_the_skip_reason():
    stats = {
        "passed": [fake_report("tests/unit/a.py::t1")],
        "skipped": [fake_report("tests/lab/x.py::t", longrepr=("x.py", 1, "Skipped: needs lab"))],
    }
    text = render_markdown(summarize(stats), {"Target": "vcsim"})
    assert "| unit |" in text and "| lab |" in text
    assert "needs lab" in text
    assert "**Target**: vcsim" in text
