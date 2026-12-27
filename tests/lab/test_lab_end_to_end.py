"""Tests that only make sense on a REAL vCenter. Run with:   pytest tests/lab --target lab

Prerequisites (see README, section "Running against the lab"):
  * the VSPHERE_LAB_* environment variables are set
  * VSPHERE_LAB_VM_FOLDER is a SANDBOX folder (everything created here is deleted afterwards)
  * the template VM has VMware Tools running and accepts the guest login

All the generic contract tests can ALSO run on the lab: `pytest tests/contract --target lab`.
The tests here add what vcsim can never prove.
"""

import pytest

pytestmark = [pytest.mark.lab]

EXPECTED_VCENTER_MAJOR_MINOR = "8.0"  # production is 8.0.3


def test_the_lab_runs_the_expected_vcenter_version(env):
    assert env.inspector.vcenter_version().startswith(EXPECTED_VCENTER_MAJOR_MINOR)


def test_full_vm_lifecycle_through_the_library(client, env):
    """Clone from a snapshot, power on, move the NIC, power off, delete: the whole story."""
    source = env.make_vm("e2e-src", snapshots=("baseline",))
    clone = env.vm_name("e2e-clone")

    client.clone_from_snapshot(source, "baseline", clone)
    assert env.inspector.vm_exists(clone)

    client.power_on(clone)
    assert env.inspector.power_state(clone) == "poweredOn"

    client.change_interface(clone, env.layout.network_b, nic_label=env.layout.nic_label)
    assert env.nic_network(clone) == env.layout.network_b

    client.power_off(clone)
    client.delete_vm(clone)
    assert not env.inspector.vm_exists(clone)
    assert env.inspector.vm_exists(source)  # the source is untouched


@pytest.mark.guest
def test_script_output_can_be_downloaded(client, env, guest, tmp_path):
    """Run a script that writes a file in the guest, then download that file."""
    user, password = guest
    vm = env.make_vm("e2e-guest", power_on=True)
    remote = f"/tmp/{env.prefix}script-output.txt"

    exit_code = client.run_script(vm, f"printf 'hello from the guest' > {remote}", user, password)
    client.download_file(vm, remote, tmp_path / "out.txt", user, password)

    assert exit_code == 0
    assert (tmp_path / "out.txt").read_text() == "hello from the guest"


@pytest.mark.guest
@pytest.mark.slow
def test_large_file_round_trip(client, env, guest, tmp_path):
    """50 MB: big enough to cross internal chunk boundaries and any default HTTP limits."""
    user, password = guest
    vm = env.make_vm("e2e-big", power_on=True)
    source = tmp_path / "big.bin"
    source.write_bytes(bytes(range(256)) * (50 * 1024 * 1024 // 256))
    remote = f"/tmp/{env.prefix}big.bin"

    client.upload_file(vm, source, remote, user, password)
    client.download_file(vm, remote, tmp_path / "big-out.bin", user, password)

    assert (tmp_path / "big-out.bin").stat().st_size == source.stat().st_size
    assert (tmp_path / "big-out.bin").read_bytes() == source.read_bytes()
