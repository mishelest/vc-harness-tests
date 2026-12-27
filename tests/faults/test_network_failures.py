"""The network breaks in the middle of things."""

import pytest

from support.adapter import VSphereConnectionError
from support.fault_proxy import drop_after_forward, drop_connection

pytestmark = pytest.mark.faults


def test_connection_dropped_during_login_raises_connection_error(proxy, proxied_client):
    proxy.add_rule(drop_connection("Login"))
    with pytest.raises(VSphereConnectionError):
        proxied_client().connect()


def test_connection_dropped_during_an_operation_raises_connection_error(
    proxy, proxied_client, env, vm
):
    client = proxied_client().connect()
    proxy.add_rule(drop_connection("PowerOnVM_Task"))

    with pytest.raises(VSphereConnectionError):
        client.power_on(vm)

    assert env.inspector.power_state(vm) == "poweredOff"  # the request never reached vCenter


def test_dropped_answer_means_the_operation_may_still_have_happened(
    proxy, proxied_client, env, vm
):
    """The scariest case. vCenter DID power the VM on, but the answer never arrived.
    The library can only say 'connection error'. Callers must check the real state
    before retrying (so they do not, e.g., clone twice)."""
    client = proxied_client().connect()
    proxy.add_rule(drop_after_forward("PowerOnVM_Task"))

    with pytest.raises(VSphereConnectionError):
        client.power_on(vm)

    assert env.inspector.power_state(vm) == "poweredOn"


def test_dropped_answer_on_clone_leaves_a_clone_the_caller_can_find(
    proxy, proxied_client, env, vm_with_snapshot
):
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("clone")
    client = proxied_client().connect()
    proxy.add_rule(drop_after_forward("CloneVM_Task"))

    with pytest.raises(VSphereConnectionError):
        client.clone_from_snapshot(source, snapshot, new_name)

    assert env.inspector.vm_exists(new_name)  # created although we got an error


def test_client_recovers_after_a_dropped_connection(proxy, proxied_client, env, vm):
    # ADAPT: pin whatever the real library does after a dropped connection
    # (recovers, or must be recreated).
    client = proxied_client().connect()
    proxy.add_rule(drop_connection("PowerOnVM_Task"))
    with pytest.raises(VSphereConnectionError):
        client.power_on(vm)

    client.power_on(vm)  # the rule was single-use; a fresh connection works

    assert env.inspector.power_state(vm) == "poweredOn"
