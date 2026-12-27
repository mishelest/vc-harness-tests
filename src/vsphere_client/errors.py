"""The library's own exceptions. Callers never see pyVmomi exceptions."""

from __future__ import annotations


class VSphereError(Exception):
    """Base class: catch this to catch everything the library raises."""


# --- connection / session ---------------------------------------------------
class VSphereConnectionError(VSphereError):
    """Cannot reach vCenter, or the TLS certificate is not trusted."""


class VSphereAuthError(VSphereError):
    """Wrong vCenter credentials, or the session is no longer authenticated."""


class PermissionDeniedError(VSphereError):
    """The vCenter user lacks the privilege for this operation."""


class OperationTimeoutError(VSphereError):
    """The operation did not finish in time. The outcome on vCenter is UNKNOWN."""


class ClientClosedError(VSphereError):
    """The client is not connected (never connected, or already closed)."""


# --- inventory --------------------------------------------------------------
class VMNotFoundError(VSphereError):
    """No VM with that name."""


class VMAlreadyExistsError(VSphereError):
    """A VM with that name already exists."""


class AmbiguousNameError(VSphereError):
    """More than one object has that name, so the library cannot choose."""


class SnapshotNotFoundError(VSphereError):
    """The VM has no snapshot with that name."""


class FolderNotFoundError(VSphereError):
    """No folder at that inventory path."""


class DatastoreNotFoundError(VSphereError):
    """No datastore with that name."""


class NetworkNotFoundError(VSphereError):
    """No network or port group with that name."""


class InterfaceNotFoundError(VSphereError):
    """The VM has no network adapter with that label."""


# --- state / tasks ----------------------------------------------------------
class InvalidPowerStateError(VSphereError):
    """The VM is in the wrong power state for the operation."""


class TaskFailedError(VSphereError):
    """A vCenter task ended in error and no more specific error applies."""


# --- guest operations -------------------------------------------------------
class GuestAuthError(VSphereError):
    """Wrong guest OS credentials (not the vCenter credentials)."""


class GuestFileNotFoundError(VSphereError):
    """The file or directory does not exist inside the guest."""


class GuestOperationError(VSphereError):
    """Any other guest operation failure (e.g. VMware Tools not running)."""
