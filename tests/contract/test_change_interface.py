"""change_interface: move a VM's network adapter to another network.

vcsim's template VM sits on a *distributed* port group ("network_a") and we switch it to a
*standard* network ("network_b"), then back. That covers both backing types.
"""

import pytest

from support.adapter import InterfaceNotFoundError, NetworkNotFoundError, VMNotFoundError

pytestmark = pytest.mark.contract


def test_switch_to_another_network(client, env, vm):
    assert env.nic_network(vm) == env.layout.network_a  # GIVEN the starting point

    client.change_interface(vm, env.layout.network_b, nic_label=env.layout.nic_label)

    assert env.nic_network(vm) == env.layout.network_b


def test_switch_there_and_back(client, env, vm):
    client.change_interface(vm, env.layout.network_b, nic_label=env.layout.nic_label)
    client.change_interface(vm, env.layout.network_a, nic_label=env.layout.nic_label)
    assert env.nic_network(vm) == env.layout.network_a


def test_switching_to_the_current_network_changes_nothing(client, env, vm):
    client.change_interface(vm, env.layout.network_a, nic_label=env.layout.nic_label)
    assert env.nic_network(vm) == env.layout.network_a


def test_hot_switch_on_a_running_vm(client, env, running_vm):
    client.change_interface(running_vm, env.layout.network_b, nic_label=env.layout.nic_label)
    assert env.nic_network(running_vm) == env.layout.network_b
    assert env.inspector.power_state(running_vm) == "poweredOn"  # still running


def test_default_adapter_label_is_used_when_none_is_given(client, env, vm):
    # ADAPT: the stand-in defaults to "Network adapter 1" (what real vCenter calls the first
    # adapter). vcsim calls it "ethernet-0", so on vcsim we must pass the label explicitly.
    if env.kind == "vcsim":
        pytest.skip("vcsim labels adapters differently ('ethernet-0')")
    client.change_interface(vm, env.layout.network_b)
    assert env.nic_network(vm) == env.layout.network_b


def test_missing_network_raises_and_changes_nothing(client, env, vm):
    with pytest.raises(NetworkNotFoundError):
        client.change_interface(vm, "no-such-network", nic_label=env.layout.nic_label)
    assert env.nic_network(vm) == env.layout.network_a


def test_missing_adapter_raises(client, env, vm):
    with pytest.raises(InterfaceNotFoundError):
        client.change_interface(vm, env.layout.network_b, nic_label="Network adapter 99")


def test_missing_vm_raises(client, env):
    with pytest.raises(VMNotFoundError):
        client.change_interface("no-such-vm", env.layout.network_b, nic_label=env.layout.nic_label)
