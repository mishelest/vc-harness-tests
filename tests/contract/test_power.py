"""power_on / power_off.

ADAPT: the stand-in treats "already in that state" as success (idempotent). If the real
library raises instead, change the expectation and keep a comment saying so.
"""

import pytest

from support.adapter import VMNotFoundError

pytestmark = pytest.mark.contract


def test_power_on_a_powered_off_vm(client, env, vm):
    client.power_on(vm)
    assert env.inspector.power_state(vm) == "poweredOn"


def test_power_off_a_powered_on_vm(client, env, running_vm):
    client.power_off(running_vm)
    assert env.inspector.power_state(running_vm) == "poweredOff"


def test_power_on_when_already_on_is_a_noop(client, env, running_vm):
    client.power_on(running_vm)  # must not raise
    assert env.inspector.power_state(running_vm) == "poweredOn"


def test_power_off_when_already_off_is_a_noop(client, env, vm):
    client.power_off(vm)  # must not raise
    assert env.inspector.power_state(vm) == "poweredOff"


def test_power_cycle(client, env, vm):
    client.power_on(vm)
    client.power_off(vm)
    client.power_on(vm)
    assert env.inspector.power_state(vm) == "poweredOn"


def test_power_on_a_vm_that_has_snapshots(client, env, vm_with_snapshot):
    name, snapshot = vm_with_snapshot
    client.power_on(name)
    assert env.inspector.power_state(name) == "poweredOn"
    assert env.inspector.snapshot_names(name) == [snapshot]  # snapshots untouched


def test_power_only_affects_the_named_vm(client, env, vm):
    bystander = env.make_vm("bystander")
    client.power_on(vm)
    assert env.inspector.power_state(bystander) == "poweredOff"


@pytest.mark.parametrize("operation", ["power_on", "power_off"])
def test_missing_vm_raises(client, operation):
    with pytest.raises(VMNotFoundError):
        getattr(client, operation)("no-such-vm")
