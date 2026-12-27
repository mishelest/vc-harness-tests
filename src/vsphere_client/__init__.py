"""STAND-IN vSphere client.

This package only exists so the test suite in ``tests/`` can be built and validated
before the real library is available. See PROMPT_FOR_CLAUDE.md for how to point
the tests at the real library.
"""

from vsphere_client.client import GuestCredentials, ScriptResult, VSphereClient
from vsphere_client.errors import (
    AmbiguousNameError,
    ClientClosedError,
    DatastoreNotFoundError,
    FolderNotFoundError,
    GuestAuthError,
    GuestFileNotFoundError,
    GuestOperationError,
    InterfaceNotFoundError,
    InvalidPowerStateError,
    NetworkNotFoundError,
    OperationTimeoutError,
    PermissionDeniedError,
    SnapshotNotFoundError,
    TaskFailedError,
    VMAlreadyExistsError,
    VMNotFoundError,
    VSphereAuthError,
    VSphereConnectionError,
    VSphereError,
)

__all__ = [
    "AmbiguousNameError",
    "ClientClosedError",
    "DatastoreNotFoundError",
    "FolderNotFoundError",
    "GuestAuthError",
    "GuestCredentials",
    "GuestFileNotFoundError",
    "GuestOperationError",
    "InterfaceNotFoundError",
    "InvalidPowerStateError",
    "NetworkNotFoundError",
    "OperationTimeoutError",
    "PermissionDeniedError",
    "ScriptResult",
    "SnapshotNotFoundError",
    "TaskFailedError",
    "VMAlreadyExistsError",
    "VMNotFoundError",
    "VSphereAuthError",
    "VSphereClient",
    "VSphereConnectionError",
    "VSphereError",
]
