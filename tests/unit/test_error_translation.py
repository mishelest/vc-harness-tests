"""The error-mapping table: "what went wrong underneath" -> "what the library raises".

This is the most important file to keep when the library moves from pyVmomi to REST.
The RIGHT column (what callers see) must not change. Only the LEFT column (what the
backend raises) is replaced by REST errors.

ADAPT: this file tests a stand-in internal function (`translate_exception`). In the real
library, point it at the equivalent function / class, or drive the same cases through the
transport layer with a fake backend that raises each low-level error.
"""

import http.client
import socket
import ssl

import pytest
import requests
from pyVmomi import vim, vmodl

from support.adapter import (
    GuestAuthError,
    GuestFileNotFoundError,
    GuestOperationError,
    InvalidPowerStateError,
    OperationTimeoutError,
    PermissionDeniedError,
    TaskFailedError,
    VMAlreadyExistsError,
    VMNotFoundError,
    VSphereAuthError,
    VSphereConnectionError,
    VSphereError,
)
from vsphere_client.client import translate_exception

pytestmark = pytest.mark.unit

CASES = [
    # (what the backend raised,                      what the library must raise)
    # --- vSphere faults ---
    (vim.fault.InvalidLogin(), VSphereAuthError),
    (vim.fault.NotAuthenticated(), VSphereAuthError),
    (vim.fault.NoPermission(), PermissionDeniedError),
    (vim.fault.InvalidPowerState(), InvalidPowerStateError),
    (vim.fault.DuplicateName(), VMAlreadyExistsError),
    (vim.fault.InvalidGuestLogin(), GuestAuthError),
    (vim.fault.FileNotFound(), GuestFileNotFoundError),
    (vim.fault.FileAlreadyExists(), GuestOperationError),
    (vim.fault.GuestOperationsUnavailable(), GuestOperationError),
    (vim.fault.GuestPermissionDenied(), GuestOperationError),
    (vmodl.fault.ManagedObjectNotFound(), VMNotFoundError),
    (vmodl.fault.SystemError(), TaskFailedError),  # any other vCenter fault
    (vim.fault.VmConfigFault(), TaskFailedError),
    # --- network and TLS ---
    (ConnectionRefusedError("refused"), VSphereConnectionError),
    (ConnectionResetError("reset"), VSphereConnectionError),
    (http.client.RemoteDisconnected("closed"), VSphereConnectionError),
    (http.client.BadStatusLine("garbage"), VSphereConnectionError),
    (socket.gaierror("unknown host"), VSphereConnectionError),
    (ssl.SSLCertVerificationError("bad cert"), VSphereConnectionError),
    (requests.exceptions.SSLError("bad cert"), VSphereConnectionError),
    (requests.exceptions.ConnectionError("down"), VSphereConnectionError),
    # --- timeouts (checked BEFORE connection errors: ConnectTimeout is both) ---
    (socket.timeout("slow"), OperationTimeoutError),
    (requests.exceptions.ReadTimeout("slow"), OperationTimeoutError),
    (requests.exceptions.ConnectTimeout("slow"), OperationTimeoutError),
]


@pytest.mark.parametrize(
    "low_level, expected", CASES, ids=[f"{type(c[0]).__name__}->{c[1].__name__}" for c in CASES]
)
def test_translation_table(low_level, expected):
    result = translate_exception(low_level)
    assert type(result) is expected


def test_every_translated_error_is_a_library_error():
    assert all(isinstance(translate_exception(low), VSphereError) for low, _ in CASES)


def test_library_errors_pass_through_unchanged():
    original = VMNotFoundError("already ours")
    assert translate_exception(original) is original


@pytest.mark.parametrize("bug", [KeyError("x"), ValueError("x"), AttributeError("x"), FileNotFoundError("x")])
def test_programming_errors_are_not_disguised(bug):
    """A bug (or a local file problem) must surface as itself, not as a vSphere error."""
    assert translate_exception(bug) is None


def test_messages_do_not_contain_credentials():
    result = translate_exception(vim.fault.InvalidLogin(msg="login failed for user admin password hunter2"))
    assert "hunter2" not in str(result)
