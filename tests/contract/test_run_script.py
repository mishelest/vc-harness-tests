"""run_script (guest operations: start a program in the guest and wait for it)."""

import pytest

from support.adapter import (
    GuestAuthError,
    InvalidPowerStateError,
    OperationTimeoutError,
    VMNotFoundError,
)

pytestmark = [pytest.mark.contract, pytest.mark.guest]

# Tests that need a real guest. They are skipped on vcsim and run with --target lab.
# (vcsim even crashes its own request handler on StartProgramInGuest for ordinary VMs.)
needs_real_guest = pytest.mark.vcsim_gap(
    "vcsim does not support guest operations on ordinary VMs (see docs/VCSIM_GAPS.md)"
)


@needs_real_guest
def test_successful_script_returns_exit_code_zero(client, running_vm, guest):
    user, password = guest
    assert client.run_script(running_vm, "exit 0", user, password) == 0


@needs_real_guest
def test_failing_script_returns_its_exit_code_instead_of_raising(client, running_vm, guest):
    # A non-zero exit code is a RESULT. Only vCenter-level problems raise.
    user, password = guest
    assert client.run_script(running_vm, "exit 3", user, password) == 3


@needs_real_guest
def test_script_with_quotes_and_special_characters(client, running_vm, guest):
    user, password = guest
    script = """echo "it's a \\"test\\" with $HOME and 'quotes'"; exit 7"""
    assert client.run_script(running_vm, script, user, password) == 7


@needs_real_guest
def test_multi_line_script(client, running_vm, guest):
    user, password = guest
    script = "x=1\nif [ $x -eq 1 ]; then\n  exit 5\nfi\nexit 9\n"
    assert client.run_script(running_vm, script, user, password) == 5


@pytest.mark.slow
@needs_real_guest
def test_script_that_runs_too_long_raises_a_timeout(client, running_vm, guest):
    user, password = guest
    with pytest.raises(OperationTimeoutError):
        client.run_script(running_vm, "sleep 30", user, password, timeout=1)


@needs_real_guest
def test_wrong_guest_password_raises_guest_auth_error(client, running_vm, guest):
    user, _ = guest
    with pytest.raises(GuestAuthError):
        client.run_script(running_vm, "exit 0", user, "wrong-password")


def test_powered_off_vm_raises(client, vm, guest):
    user, password = guest
    with pytest.raises(InvalidPowerStateError):
        client.run_script(vm, "exit 0", user, password)


def test_missing_vm_raises(client, guest):
    user, password = guest
    with pytest.raises(VMNotFoundError):
        client.run_script("no-such-vm", "exit 0", user, password)
