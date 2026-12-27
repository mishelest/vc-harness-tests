"""vCenter says "no" (permissions) or "who are you?" (expired session).

The proxy answers with a real SOAP fault, exactly as vCenter would.
"""

import pytest

from support.adapter import (
    InvalidPowerStateError,
    PermissionDeniedError,
    TaskFailedError,
    VSphereAuthError,
)
from support.fault_proxy import respond_with_fault, run_before

pytestmark = pytest.mark.faults

NO_PERMISSION_DETAIL = "<privilegeId>VirtualMachine.Inventory.Delete</privilegeId>"


def test_no_permission_to_delete_raises_and_keeps_the_vm(proxy, proxied_client, env, vm):
    client = proxied_client().connect()
    proxy.add_rule(
        respond_with_fault("Destroy_Task", "NoPermission", "Permission to perform this operation was denied.", NO_PERMISSION_DETAIL)
    )

    with pytest.raises(PermissionDeniedError):
        client.delete_vm(vm)

    assert env.inspector.vm_exists(vm)


def test_no_permission_to_clone_raises_and_creates_nothing(
    proxy, proxied_client, env, vm_with_snapshot
):
    source, snapshot = vm_with_snapshot
    client = proxied_client().connect()
    proxy.add_rule(
        respond_with_fault("CloneVM_Task", "NoPermission", "Permission to perform this operation was denied.", NO_PERMISSION_DETAIL)
    )
    before = env.inspector.vm_names()

    with pytest.raises(PermissionDeniedError):
        client.clone_from_snapshot(source, snapshot, env.vm_name("clone"))

    assert env.inspector.vm_names() == before


def test_expired_session_raises_auth_error(proxy, proxied_client, vm):
    client = proxied_client().connect()
    proxy.add_rule(
        respond_with_fault("PowerOnVM_Task", "NotAuthenticated", "The session is not authenticated.")
    )

    with pytest.raises(VSphereAuthError):
        client.power_on(vm)


def test_expired_session_is_not_retried_with_other_credentials(proxy, proxied_client, vm):
    """Security rule: an auth failure must never trigger a re-login with a stronger account.
    ADAPT: if the real library re-logs-in on session expiry, pin that behaviour instead
    (and make sure it re-uses the SAME credentials)."""
    client = proxied_client().connect()
    logins_after_connect = proxy.seen_requests.count("Login")
    proxy.add_rule(
        respond_with_fault("PowerOnVM_Task", "NotAuthenticated", "The session is not authenticated.")
    )

    with pytest.raises(VSphereAuthError):
        client.power_on(vm)

    assert proxy.seen_requests.count("Login") == logins_after_connect


def test_unexpected_vcenter_fault_becomes_a_task_failed_error(proxy, proxied_client, vm):
    client = proxied_client().connect()
    proxy.add_rule(
        respond_with_fault("ReconfigVM_Task", "RuntimeFault", "Something went wrong inside vCenter.")
    )

    with pytest.raises(TaskFailedError):
        client.change_interface(vm, "VM Network", nic_label="ethernet-0")


def test_someone_else_powers_on_the_vm_at_the_same_moment(proxy, proxied_client, env, vm):
    """Race: the library sees 'off', but before its PowerOn call arrives somebody else powers
    the VM on. vCenter then rejects ours with InvalidPowerState. The goal state (powered on)
    is reached, so the library must report success."""
    client = proxied_client().connect()
    proxy.add_rule(run_before("PowerOnVM_Task", lambda: env.inspector.set_power(vm, True)))

    client.power_on(vm)  # must NOT raise

    assert env.inspector.power_state(vm) == "poweredOn"


def test_someone_else_powers_on_the_vm_but_we_wanted_it_off(proxy, proxied_client, env, running_vm):
    """Same race, opposite goal: we want OFF, VM is turned off by someone else first -> fine."""
    client = proxied_client().connect()
    proxy.add_rule(run_before("PowerOffVM_Task", lambda: env.inspector.set_power(running_vm, False)))

    client.power_off(running_vm)

    assert env.inspector.power_state(running_vm) == "poweredOff"


def test_invalid_power_state_that_is_not_our_goal_still_raises(proxy, proxied_client, env, vm):
    """vCenter rejects PowerOn and the VM really is still off. That is a genuine error:
    the 'someone else did it already' shortcut must NOT hide it."""
    client = proxied_client().connect()
    proxy.add_rule(
        respond_with_fault("PowerOnVM_Task", "InvalidPowerState", "The attempted operation cannot be performed in the current state.",
                           '<requestedState>poweredOn</requestedState><existingState>poweredOff</existingState>')
    )  # fmt: skip

    with pytest.raises(InvalidPowerStateError):
        client.power_on(vm)
    assert env.inspector.power_state(vm) == "poweredOff"
