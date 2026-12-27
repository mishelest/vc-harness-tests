"""upload_file / download_file (guest operations).

Guest operations use the GUEST OS credentials (`guest` fixture), not the vCenter ones.
The VM must be powered on and have VMware Tools running.

The simplest self-contained check is a round trip: upload a local file, download it
again, compare. That needs no pre-existing file inside the guest.
"""

import pytest

from support.adapter import (
    GuestAuthError,
    GuestFileNotFoundError,
    GuestOperationError,
    InvalidPowerStateError,
    VMNotFoundError,
)

pytestmark = [pytest.mark.contract, pytest.mark.guest]

GUEST_DIR = "/tmp"

# Tests that need a real guest. They are skipped on vcsim and run with --target lab.
needs_real_guest = pytest.mark.vcsim_gap(
    "vcsim does not support guest operations on ordinary VMs (see docs/VCSIM_GAPS.md)"
)


def guest_path(env, name):
    """A unique path inside the guest, so tests never collide."""
    return f"{GUEST_DIR}/{env.prefix}{name}"


# ------------------------------------------------------------------ round trips
@needs_real_guest
def test_upload_then_download_returns_the_same_bytes(client, env, running_vm, guest, tmp_path):
    user, password = guest
    source = tmp_path / "in.txt"
    source.write_bytes(b"hello from the test suite\n")
    remote = guest_path(env, "roundtrip.txt")

    sent = client.upload_file(running_vm, source, remote, user, password)
    received_path = tmp_path / "out.txt"
    received = client.download_file(running_vm, remote, received_path, user, password)

    assert sent == received == len(b"hello from the test suite\n")
    assert received_path.read_bytes() == source.read_bytes()


@needs_real_guest
def test_binary_content_survives_the_round_trip(client, env, running_vm, guest, tmp_path):
    """Every possible byte value, to catch any text/encoding mangling."""
    user, password = guest
    payload = bytes(range(256)) * 40
    source = tmp_path / "in.bin"
    source.write_bytes(payload)
    remote = guest_path(env, "binary.bin")

    client.upload_file(running_vm, source, remote, user, password)
    client.download_file(running_vm, remote, tmp_path / "out.bin", user, password)

    assert (tmp_path / "out.bin").read_bytes() == payload


@needs_real_guest
def test_empty_file_round_trip(client, env, running_vm, guest, tmp_path):
    user, password = guest
    source = tmp_path / "empty"
    source.write_bytes(b"")
    remote = guest_path(env, "empty")

    assert client.upload_file(running_vm, source, remote, user, password) == 0
    assert client.download_file(running_vm, remote, tmp_path / "empty-out", user, password) == 0
    assert (tmp_path / "empty-out").read_bytes() == b""


@needs_real_guest
def test_upload_over_an_existing_file_needs_overwrite(client, env, running_vm, guest, tmp_path):
    user, password = guest
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"first")
    second.write_bytes(b"second!")
    remote = guest_path(env, "overwrite.txt")
    client.upload_file(running_vm, first, remote, user, password)

    # ADAPT: does the real library overwrite silently, or refuse?
    with pytest.raises(GuestOperationError):
        client.upload_file(running_vm, second, remote, user, password)

    client.upload_file(running_vm, second, remote, user, password, overwrite=True)
    client.download_file(running_vm, remote, tmp_path / "out", user, password)
    assert (tmp_path / "out").read_bytes() == b"second!"


# ------------------------------------------------------------------ failure cases
@needs_real_guest
def test_download_of_a_missing_guest_file_raises_and_leaves_no_local_file(
    client, env, running_vm, guest, tmp_path
):
    user, password = guest
    target = tmp_path / "never-created"
    with pytest.raises(GuestFileNotFoundError):
        client.download_file(running_vm, guest_path(env, "does-not-exist"), target, user, password)
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []  # no ".part" leftovers either


def test_upload_of_a_missing_local_file_raises_before_touching_vcenter(
    client, env, running_vm, guest, tmp_path
):
    user, _ = guest
    with pytest.raises(FileNotFoundError):  # plain Python error: the caller's mistake
        client.upload_file(running_vm, tmp_path / "missing", guest_path(env, "x"), user, "pw")


@needs_real_guest
def test_wrong_guest_password_raises_guest_auth_error(client, env, running_vm, guest, tmp_path):
    user, _ = guest
    with pytest.raises(GuestAuthError):
        client.download_file(running_vm, "/etc/hostname", tmp_path / "x", user, "wrong-password")


@needs_real_guest
def test_wrong_guest_password_does_not_create_a_local_file(client, env, running_vm, guest, tmp_path):
    user, _ = guest
    with pytest.raises(GuestAuthError):
        client.download_file(running_vm, "/etc/hostname", tmp_path / "x", user, "wrong-password")
    assert list(tmp_path.iterdir()) == []


def test_guest_operations_need_a_powered_on_vm(client, env, vm, guest, tmp_path):
    user, password = guest
    source = tmp_path / "in"
    source.write_bytes(b"x")
    with pytest.raises(InvalidPowerStateError):
        client.upload_file(vm, source, guest_path(env, "x"), user, password)
    with pytest.raises(InvalidPowerStateError):
        client.download_file(vm, "/etc/hostname", tmp_path / "out", user, password)


def test_missing_vm_raises(client, guest, tmp_path):
    user, password = guest
    with pytest.raises(VMNotFoundError):
        client.download_file("no-such-vm", "/etc/hostname", tmp_path / "out", user, password)


def test_vm_without_running_vmware_tools_raises_guest_operation_error(client, env, running_vm, guest, tmp_path):
    """On vcsim no VM has VMware Tools, so this is the normal state there. On a real vCenter
    the same error appears when Tools are stopped or not installed."""
    if env.kind != "vcsim":
        pytest.skip("the lab template has VMware Tools running")
    user, password = guest
    source = tmp_path / "in"
    source.write_bytes(b"x")
    with pytest.raises(GuestOperationError):
        client.upload_file(running_vm, source, guest_path(env, "x"), user, password)
    with pytest.raises(GuestOperationError):
        client.download_file(running_vm, "/etc/hostname", tmp_path / "out", user, password)
