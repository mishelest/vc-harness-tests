"""Secrets must never leak into logs or error messages.

These tests do not care HOW the library logs, only that no password shows up anywhere.
"""

import logging

import pytest

from support.adapter import VMNotFoundError, VSphereAuthError

pytestmark = pytest.mark.contract


def test_vcenter_password_never_appears_in_logs(make_client, env, vm, caplog):
    caplog.set_level(logging.DEBUG)  # capture even the most verbose output, from every logger

    with make_client() as client:
        client.power_on(vm)
        client.power_off(vm)
        with pytest.raises(VMNotFoundError):
            client.power_on("no-such-vm")

    assert env.connection.password not in caplog.text


def test_wrong_password_is_not_echoed_in_the_error_or_logs(make_client, caplog):
    caplog.set_level(logging.DEBUG)
    secret = "my-very-secret-wrong-password"

    with pytest.raises(VSphereAuthError) as error:
        make_client(password=secret).connect()

    assert secret not in str(error.value)
    assert secret not in repr(error.value)
    assert secret not in caplog.text


def test_guest_password_never_appears_in_logs_or_errors(client, env, vm, guest, tmp_path, caplog):
    """Uses a powered-off VM, so the call fails early - the password still must not leak."""
    from support.adapter import InvalidPowerStateError

    caplog.set_level(logging.DEBUG)
    user, password = guest
    source = tmp_path / "in"
    source.write_bytes(b"x")

    with pytest.raises(InvalidPowerStateError) as error:
        client.upload_file(vm, source, "/tmp/x", user, password)

    assert password not in str(error.value)
    assert password not in caplog.text
