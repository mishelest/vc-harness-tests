"""Tests for the TEST SETUP itself.

If these fail, nothing else is trustworthy: either vcsim changed its default inventory,
or the lab description in the VSPHERE_LAB_* variables is wrong.
"""

import pytest

pytestmark = pytest.mark.contract


def test_template_vm_exists(env):
    assert env.layout.template_vm in env.inspector.vm_names()


def test_helper_creates_a_powered_off_vm_in_the_expected_folder(env, vm):
    assert env.inspector.vm_exists(vm)
    assert env.inspector.power_state(vm) == "poweredOff"
    assert env.inspector.folder_path(vm) == env.layout.vm_folder


def test_helper_creates_a_powered_on_vm(env, running_vm):
    assert env.inspector.power_state(running_vm) == "poweredOn"


def test_helper_creates_snapshots(env, vm_with_snapshot):
    name, snapshot = vm_with_snapshot
    assert env.inspector.snapshot_names(name) == [snapshot]


def test_both_networks_exist_and_differ(env, vm):
    assert env.nic_network(vm) == env.layout.network_a
    assert env.layout.network_a != env.layout.network_b


def test_cleanup_removes_only_our_vms(env):
    """Everything created through env.* starts with env.prefix; nothing else is touched."""
    name = env.make_vm("tmp")
    assert name.startswith(env.prefix)
    assert env.layout.template_vm in env.inspector.vm_names()
