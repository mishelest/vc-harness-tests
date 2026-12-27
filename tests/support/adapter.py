"""THE ONE FILE that knows how to talk to the library under test.

Tests never import the library directly. They import from here:

    from support.adapter import build_client, VMNotFoundError, ...

This file gives the tests a *stable* vocabulary:
  * the exception names (``VMNotFoundError`` ...),
  * the operation names and arguments (``clone_from_snapshot(...)`` ...).

When you point the suite at the REAL library, you change THIS file (see
PROMPT_FOR_CLAUDE.md), not the tests. The same file is what you edit again after the
refactor if the public API changes on purpose.

Keep it a thin translation layer. No logic, no retries, no "fixing" behaviour here:
if the real library behaves differently from what a test expects, that is a finding
to record in the test (look for "ADAPT:" comments), not something to hide in here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

# --- ADAPT: import the REAL library here -------------------------------------
from vsphere_client import (  # noqa: F401  (re-exported for the tests)
    AmbiguousNameError,
    ClientClosedError,
    DatastoreNotFoundError,
    FolderNotFoundError,
    GuestAuthError,
    GuestCredentials,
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
    VSphereClient,
    VSphereConnectionError,
    VSphereError,
)

# Every exception type the library can raise on purpose (used by tests/unit/test_errors.py).
# ADAPT: list the real library's exception classes.
ALL_ERROR_TYPES = (
    AmbiguousNameError, ClientClosedError, DatastoreNotFoundError, FolderNotFoundError,
    GuestAuthError, GuestFileNotFoundError, GuestOperationError, InterfaceNotFoundError,
    InvalidPowerStateError, NetworkNotFoundError, OperationTimeoutError, PermissionDeniedError,
    SnapshotNotFoundError, TaskFailedError, VMAlreadyExistsError, VMNotFoundError,
    VSphereAuthError, VSphereConnectionError,
)  # fmt: skip

# The logger name the library logs to (used by the "no secrets in logs" test).
# ADAPT: the real library's logger name, or "" (root logger) if unsure.
LIBRARY_LOGGER = "vsphere_client"


class ClientAdapter:
    """What the tests call. Every method forwards to the real library."""

    def __init__(self, real_client: Any) -> None:
        self._real = real_client

    # -- lifecycle -------------------------------------------------------------
    def connect(self) -> "ClientAdapter":
        self._real.connect()  # ADAPT: how does the real library open its session?
        return self

    def close(self) -> None:
        self._real.close()  # ADAPT

    def __enter__(self) -> "ClientAdapter":
        return self.connect()

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # -- operations ----------------------------------------------------------------
    def power_on(self, vm: str) -> None:
        self._real.power_on(vm)  # ADAPT

    def power_off(self, vm: str) -> None:
        self._real.power_off(vm)  # ADAPT

    def delete_vm(self, vm: str, *, force: bool = False) -> None:
        self._real.delete_vm(vm, force=force)  # ADAPT

    def clone_from_snapshot(
        self,
        source_vm: str,
        snapshot: str,
        new_name: str,
        *,
        folder: Optional[str] = None,
        datastore: Optional[str] = None,
        linked: bool = False,
        power_on: bool = False,
    ) -> str:
        """Returns the name of the new VM."""
        return self._real.clone_vm_from_snapshot(  # ADAPT
            source_vm,
            snapshot,
            new_name,
            folder=folder,
            datastore=datastore,
            linked=linked,
            power_on=power_on,
        )

    def change_interface(self, vm: str, network: str, *, nic_label: Optional[str] = None) -> None:
        kwargs = {"nic_label": nic_label} if nic_label else {}
        self._real.change_interface(vm, network, **kwargs)  # ADAPT

    def download_file(
        self, vm: str, guest_path: str, local_path: Path, guest_user: str, guest_password: str
    ) -> int:
        """Returns the number of bytes written."""
        credentials = GuestCredentials(guest_user, guest_password)  # ADAPT
        return self._real.download_file(vm, guest_path, local_path, credentials)  # ADAPT

    def upload_file(
        self,
        vm: str,
        local_path: Path,
        guest_path: str,
        guest_user: str,
        guest_password: str,
        *,
        overwrite: bool = False,
    ) -> int:
        """Returns the number of bytes sent."""
        credentials = GuestCredentials(guest_user, guest_password)  # ADAPT
        return self._real.upload_file(  # ADAPT
            vm, local_path, guest_path, credentials, overwrite=overwrite
        )

    def run_script(
        self,
        vm: str,
        script: str,
        guest_user: str,
        guest_password: str,
        *,
        timeout: Optional[float] = None,
    ) -> int:
        """Returns the script's exit code. A non-zero exit code is not an error."""
        credentials = GuestCredentials(guest_user, guest_password)  # ADAPT
        result = self._real.run_script(vm, script, credentials, timeout=timeout)  # ADAPT
        return int(result.exit_code)  # ADAPT: normalise whatever the real library returns


def build_client(
    *,
    host: str,
    port: int,
    username: str,
    password: str,
    ca_bundle: Optional[str],
    timeout: float = 30.0,
) -> ClientAdapter:
    """Create (but do not connect) a client. Called by the fixtures in conftest.py."""
    real = VSphereClient(  # ADAPT: the real constructor
        host, username, password, port=port, ca_bundle=ca_bundle, timeout=timeout
    )
    return ClientAdapter(real)
