"""A slow vCenter. The proxy delays one SOAP call; the client has a short timeout.

Important idea: after a timeout the outcome is UNKNOWN. The request may still be executed
by vCenter. The library must say "timed out" (not "failed"), and the caller must check
the real state before retrying.
"""

import time

import pytest

from support.adapter import OperationTimeoutError
from support.fault_proxy import delay

pytestmark = pytest.mark.faults


def test_slow_login_raises_a_timeout(proxy, proxied_client):
    proxy.add_rule(delay("Login", seconds=3))
    with pytest.raises(OperationTimeoutError):
        proxied_client(timeout=1).connect()


def test_slow_operation_raises_a_timeout_instead_of_hanging(proxy, proxied_client, vm):
    client = proxied_client(timeout=1).connect()
    proxy.add_rule(delay("PowerOnVM_Task", seconds=3))

    started = time.monotonic()
    with pytest.raises(OperationTimeoutError):
        client.power_on(vm)

    assert time.monotonic() - started < 2.5  # gave up near the 1s limit, not after 3s


def test_after_a_timeout_the_real_outcome_is_unknown_but_checkable(
    proxy, proxied_client, env, vm
):
    """The proxy still forwards the delayed request, so the VM DOES end up powered on,
    although the caller was told 'timeout'. This is why callers must reconcile."""
    client = proxied_client(timeout=1).connect()
    proxy.add_rule(delay("PowerOnVM_Task", seconds=2))

    with pytest.raises(OperationTimeoutError):
        client.power_on(vm)

    deadline = time.monotonic() + 10
    while env.inspector.power_state(vm) != "poweredOn" and time.monotonic() < deadline:
        time.sleep(0.2)
    assert env.inspector.power_state(vm) == "poweredOn"


def test_client_is_usable_again_after_a_timeout(proxy, proxied_client, env, running_vm):
    # ADAPT: if the real library marks the client unusable after a timeout, pin that instead.
    client = proxied_client(timeout=1).connect()
    proxy.add_rule(delay("PowerOffVM_Task", seconds=2))
    with pytest.raises(OperationTimeoutError):
        client.power_off(running_vm)

    time.sleep(2.5)  # let the delayed request drain (it powers the VM off in the end)
    client.power_on(running_vm)  # a normal call works again
    assert env.inspector.power_state(running_vm) == "poweredOn"
