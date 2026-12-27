"""Connecting, logging in, and what happens when that goes wrong.

Reading guide for newcomers: every test has three parts, marked by comments:
  GIVEN  - the situation we set up
  WHEN   - the one thing we do
  THEN   - what we check afterwards
"""

import pytest

from support.adapter import (
    ClientClosedError,
    VSphereAuthError,
    VSphereConnectionError,
)
from support.vcsim import free_port

pytestmark = pytest.mark.contract


def test_connects_with_valid_credentials(make_client, env):
    # WHEN we connect with the right credentials
    client = make_client().connect()
    # THEN a session exists on vCenter (the Inspector's own session + ours)
    assert env.inspector.session_count() >= 2
    client.close()


def test_wrong_password_raises_auth_error(make_client):
    with pytest.raises(VSphereAuthError):
        make_client(password="definitely-wrong").connect()


def test_wrong_username_raises_auth_error(make_client):
    with pytest.raises(VSphereAuthError):
        make_client(username="nobody").connect()


def test_failed_login_does_not_leave_a_session_behind(make_client, env):
    # GIVEN the number of sessions before
    before = env.inspector.session_count()
    # WHEN a login fails
    with pytest.raises(VSphereAuthError):
        make_client(password="definitely-wrong").connect()
    # THEN no extra session exists
    assert env.inspector.session_count() == before


def test_nothing_listening_raises_connection_error(make_client):
    # GIVEN a port where nothing is listening
    with pytest.raises(VSphereConnectionError):
        make_client(host="127.0.0.1", port=free_port(), timeout=5).connect()


def test_unknown_host_name_raises_connection_error(make_client):
    # ".invalid" is reserved: it can never resolve
    with pytest.raises(VSphereConnectionError):
        make_client(host="vcenter.does-not-exist.invalid", port=443, timeout=5).connect()


def test_operation_before_connect_raises_client_closed(make_client):
    client = make_client()  # created, but connect() never called
    with pytest.raises(ClientClosedError):
        client.power_on("any-vm")


def test_operation_after_close_raises_client_closed(make_client):
    client = make_client().connect()
    client.close()
    with pytest.raises(ClientClosedError):
        client.power_on("any-vm")


def test_close_twice_is_harmless(make_client):
    client = make_client().connect()
    client.close()
    client.close()  # must not raise


def test_connect_twice_does_not_open_a_second_session(make_client, env):
    before = env.inspector.session_count()
    client = make_client().connect()
    client.connect()
    assert env.inspector.session_count() == before + 1


def test_context_manager_closes_the_client(make_client):
    with make_client() as client:
        pass
    with pytest.raises(ClientClosedError):
        client.power_on("any-vm")


def test_context_manager_closes_even_when_the_body_raises(make_client, env):
    before = env.inspector.session_count()
    with pytest.raises(RuntimeError):
        with make_client():
            raise RuntimeError("something in the caller's code failed")
    assert env.inspector.session_count() == before
