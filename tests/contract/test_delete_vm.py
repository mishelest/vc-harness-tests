"""delete_vm, including the awkward states (powered on, snapshots, deleted twice).

ADAPT: several expectations below describe the stand-in's rules ("powered on needs
force=True"). Run them against the real library and change the EXPECTATION to match
what the real code does today, and say so in a comment. This suite records today's
behaviour so the refactor can keep it.
"""

import pytest

from support.adapter import AmbiguousNameError, InvalidPowerStateError, VMNotFoundError

pytestmark = pytest.mark.contract


def test_delete_a_powered_off_vm(client, env, vm):
    client.delete_vm(vm)
    assert not env.inspector.vm_exists(vm)


def test_delete_only_removes_the_named_vm(client, env, vm):
    bystander = env.make_vm("bystander")
    client.delete_vm(vm)
    assert env.inspector.vm_exists(bystander)
    assert env.inspector.vm_exists(env.layout.template_vm)


def test_delete_a_vm_that_has_snapshots(client, env, vm_with_snapshot):
    name, _ = vm_with_snapshot
    client.delete_vm(name)
    assert not env.inspector.vm_exists(name)


# ------------------------------------------------------------ powered-on VM
def test_delete_powered_on_vm_is_refused_by_default(client, env, running_vm):
    # ADAPT: does the real library refuse, auto-power-off, or raise something else?
    with pytest.raises(InvalidPowerStateError):
        client.delete_vm(running_vm)
    # the VM must be completely untouched
    assert env.inspector.vm_exists(running_vm)
    assert env.inspector.power_state(running_vm) == "poweredOn"


def test_delete_powered_on_vm_with_force(client, env, running_vm):
    client.delete_vm(running_vm, force=True)
    assert not env.inspector.vm_exists(running_vm)


# ------------------------------------------------------------ not found / twice
def test_delete_missing_vm_raises(client):
    with pytest.raises(VMNotFoundError):
        client.delete_vm("no-such-vm")


def test_deleting_twice_raises_the_second_time(client, env, vm):
    # ADAPT: is a second delete an error (stand-in) or silently fine (idempotent)?
    client.delete_vm(vm)
    with pytest.raises(VMNotFoundError):
        client.delete_vm(vm)


def test_delete_refuses_when_the_name_is_ambiguous(client, env):
    # GIVEN two VMs with the same name in different folders
    name = env.make_vm("twin")
    env.inspector.clone_vm(env.layout.template_vm, name, folder_path=env.make_folder("other"))
    # WHEN we try to delete by name  THEN nothing is deleted
    with pytest.raises(AmbiguousNameError):
        client.delete_vm(name)
    assert env.inspector.vm_names().count(name) == 2
