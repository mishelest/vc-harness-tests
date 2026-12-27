"""Things that need no vCenter at all: the exception family and argument checking.

ADAPT: the real library may check arguments in a different order (for example "client is
closed" before "bad name"). Adjust the expectations, keep one test per rule.
"""

import pytest

from support.adapter import ALL_ERROR_TYPES, GuestCredentials, VSphereError, build_client

pytestmark = pytest.mark.unit


# --------------------------------------------------------------- exception family
@pytest.mark.parametrize("error_type", ALL_ERROR_TYPES, ids=lambda t: t.__name__)
def test_every_library_error_derives_from_the_base_error(error_type):
    """Callers can write `except VSphereError` and catch everything we raise."""
    assert issubclass(error_type, VSphereError)


@pytest.mark.parametrize("error_type", ALL_ERROR_TYPES, ids=lambda t: t.__name__)
def test_every_library_error_carries_a_message(error_type):
    assert "something specific" in str(error_type("something specific"))


def test_error_names_are_unique():
    names = [t.__name__ for t in ALL_ERROR_TYPES]
    assert len(names) == len(set(names))


# --------------------------------------------------------------- secrets in repr
def test_guest_credentials_hide_the_password_in_repr():
    credentials = GuestCredentials("root", "super-secret-pw")
    assert "super-secret-pw" not in repr(credentials)
    assert "super-secret-pw" not in str(credentials)


# --------------------------------------------------------------- argument checking
@pytest.fixture
def unconnected():
    """A client that was never connected. Argument errors must be reported anyway."""
    return build_client(host="vc.invalid", port=443, username="u", password="p", ca_bundle=None)


EMPTY_VALUES = ["", "   "]


@pytest.mark.parametrize("bad", EMPTY_VALUES)
def test_power_on_rejects_empty_vm_name(unconnected, bad):
    with pytest.raises(ValueError):
        unconnected.power_on(bad)


@pytest.mark.parametrize("bad", EMPTY_VALUES)
def test_power_off_rejects_empty_vm_name(unconnected, bad):
    with pytest.raises(ValueError):
        unconnected.power_off(bad)


@pytest.mark.parametrize("bad", EMPTY_VALUES)
def test_delete_rejects_empty_vm_name(unconnected, bad):
    with pytest.raises(ValueError):
        unconnected.delete_vm(bad)


@pytest.mark.parametrize("field", ["source_vm", "snapshot", "new_name"])
@pytest.mark.parametrize("bad", EMPTY_VALUES)
def test_clone_rejects_empty_names(unconnected, field, bad):
    arguments = {"source_vm": "src", "snapshot": "snap", "new_name": "new"}
    arguments[field] = bad
    with pytest.raises(ValueError):
        unconnected.clone_from_snapshot(**arguments)


@pytest.mark.parametrize("bad", EMPTY_VALUES)
def test_change_interface_rejects_empty_network(unconnected, bad):
    with pytest.raises(ValueError):
        unconnected.change_interface("vm", bad)


@pytest.mark.parametrize("bad", EMPTY_VALUES)
def test_run_script_rejects_empty_script(unconnected, bad):
    with pytest.raises(ValueError):
        unconnected.run_script("vm", bad, "user", "pw")


def test_none_is_rejected_like_an_empty_name(unconnected):
    with pytest.raises(ValueError):
        unconnected.power_on(None)  # type: ignore[arg-type]
