"""Sessions must not leak.

TARGET TESTS FOR THE REFACTOR
-----------------------------
The real library uses SmartConnect incorrectly. The usual symptom is one new vCenter
session per operation that is never logged out. These tests describe the CORRECT
behaviour: one session per client, released on close.

When you run them against the real (old) code and they fail, do not delete them.
Mark them like this and write the reason:

    @pytest.mark.xfail(strict=True, reason="SmartConnect leak, fixed by transport refactor")

`strict=True` means: when the refactor fixes the leak, the test "unexpectedly passes",
the pipeline goes red, and you remove the xfail line. That is how the suite proves
the refactor fixed the bug.
"""

import pytest

pytestmark = pytest.mark.contract


def test_many_operations_use_one_session(make_client, env, running_vm):
    # GIVEN the baseline session count (the Inspector's own session counts as 1)
    baseline = env.inspector.session_count()
    client = make_client().connect()

    # WHEN we do many operations
    for _ in range(10):
        client.power_on(running_vm)  # already on: a cheap, harmless operation

    # THEN we still hold exactly one session
    assert env.inspector.session_count() == baseline + 1


def test_close_releases_the_session(make_client, env, running_vm):
    baseline = env.inspector.session_count()
    client = make_client().connect()
    client.power_on(running_vm)
    client.close()
    assert env.inspector.session_count() == baseline


def test_many_short_lived_clients_do_not_leak_sessions(make_client, env, running_vm):
    baseline = env.inspector.session_count()
    for _ in range(5):
        with make_client() as client:
            client.power_on(running_vm)
    assert env.inspector.session_count() == baseline


def test_failed_operation_does_not_leak_the_session(make_client, env):
    from support.adapter import VMNotFoundError

    baseline = env.inspector.session_count()
    with make_client() as client:
        with pytest.raises(VMNotFoundError):
            client.power_on("no-such-vm")
    assert env.inspector.session_count() == baseline
