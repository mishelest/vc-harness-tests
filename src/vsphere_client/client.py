"""STAND-IN vSphere client built on pyVmomi.

It is deliberately plain: one class, synchronous, one pyVmomi connection per client.
The point is to give the tests something realistic to run against.
The real library replaces this (see PROMPT_FOR_CLAUDE.md).
"""

from __future__ import annotations

import functools
import http.client
import logging
import shlex
import socket
import ssl
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional, TypeVar

import requests
from pyVim.connect import Disconnect, SmartConnect
from pyVmomi import vim, vmodl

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

log = logging.getLogger("vsphere_client")

F = TypeVar("F", bound=Callable[..., Any])

POWERED_ON = "poweredOn"
POWERED_OFF = "poweredOff"
POLL_INTERVAL_SECONDS = 0.1


# ---------------------------------------------------------------------------
# Small data types
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GuestCredentials:
    """Login for the guest operating system (NOT the vCenter login)."""

    username: str
    password: str = field(repr=False)  # repr=False: never printed in logs/tracebacks


@dataclass(frozen=True)
class ScriptResult:
    """Outcome of run_script. A non-zero exit code is a result, not an exception."""

    exit_code: int


# ---------------------------------------------------------------------------
# Error translation: "what pyVmomi / the network raised" -> "what we raise"
# Tested one by one in tests/unit/test_error_translation.py
# ---------------------------------------------------------------------------
def translate_exception(exc: BaseException) -> Optional[VSphereError]:
    """Convert a low-level exception into the library's own exception.

    Returns None when the exception is not one we know how to translate
    (for example a bug); the caller then re-raises the original.
    """
    if isinstance(exc, VSphereError):
        return exc

    # --- network / TLS ---------------------------------------------------
    if isinstance(exc, (socket.timeout, requests.Timeout)):
        return OperationTimeoutError(f"timed out talking to vSphere: {exc}")
    if isinstance(exc, (ssl.SSLError, requests.exceptions.SSLError)):
        return VSphereConnectionError(f"TLS error (certificate not trusted?): {exc}")
    if isinstance(
        exc,
        (ConnectionError, socket.gaierror, http.client.HTTPException, requests.ConnectionError),
    ):
        return VSphereConnectionError(f"cannot reach vSphere: {exc}")

    # --- vSphere faults (order matters: specific before general) ------------
    if isinstance(exc, vim.fault.InvalidLogin):
        return VSphereAuthError("vCenter login failed (wrong username or password)")
    if isinstance(exc, vim.fault.NotAuthenticated):
        return VSphereAuthError("vCenter session is not authenticated (expired?)")
    if isinstance(exc, vim.fault.NoPermission):
        return PermissionDeniedError(f"permission denied: {exc.msg or exc}")
    if isinstance(exc, vim.fault.InvalidPowerState):
        return InvalidPowerStateError(f"wrong power state: {exc.msg or exc}")
    if isinstance(exc, vim.fault.DuplicateName):
        return VMAlreadyExistsError(f"name already in use: {exc.msg or exc}")
    if isinstance(exc, vim.fault.InvalidGuestLogin):
        return GuestAuthError("guest login failed (wrong guest username or password)")
    if isinstance(exc, vim.fault.FileNotFound):
        return GuestFileNotFoundError(f"file not found: {exc.msg or exc}")
    if isinstance(exc, vim.fault.FileAlreadyExists):
        return GuestOperationError(f"file already exists: {exc.msg or exc}")
    if isinstance(exc, vim.fault.GuestOperationsFault):  # Tools not running, etc.
        return GuestOperationError(f"guest operation failed: {exc.msg or exc}")
    if isinstance(exc, vmodl.fault.ManagedObjectNotFound):
        return VMNotFoundError("object no longer exists (deleted by someone else?)")
    if isinstance(exc, vmodl.MethodFault):
        return TaskFailedError(f"vSphere reported a fault: {exc.msg or type(exc).__name__}")
    return None


def _operation(func: F) -> F:
    """Decorator for public operations: translate errors, log outcome and duration."""

    @functools.wraps(func)
    def inner(self: "VSphereClient", *args: Any, **kwargs: Any) -> Any:
        started = time.monotonic()
        op = func.__name__
        try:
            result = func(self, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - translated or re-raised right below
            translated = translate_exception(exc)
            elapsed = time.monotonic() - started
            if translated is None:
                log.error("op=%s outcome=unexpected_error duration=%.3fs", op, elapsed)
                raise
            log.warning(
                "op=%s outcome=%s duration=%.3fs", op, type(translated).__name__, elapsed
            )
            if translated is exc:
                raise
            raise translated from exc
        log.info("op=%s outcome=ok duration=%.3fs", op, time.monotonic() - started)
        return result

    return inner  # type: ignore[return-value]


def _require_name(value: str, what: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be a non-empty string")


# ---------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------
class VSphereClient:
    """Thin client for common VM operations.

    Usage::

        with VSphereClient("vc.example.com", "user", "pass", ca_bundle="ca.pem") as c:
            c.power_on("my-vm")
    """

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        *,
        port: int = 443,
        ca_bundle: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        _require_name(host, "host")
        _require_name(username, "username")
        self._host = host
        self._port = port
        self._username = username
        self._password: Optional[str] = password
        self._ca_bundle = ca_bundle
        self._timeout = timeout
        self._si: Any = None
        self._content: Any = None

    def __repr__(self) -> str:  # no password, ever
        return f"VSphereClient(host={self._host!r}, port={self._port}, username={self._username!r})"

    # -- connection lifecycle ------------------------------------------------
    def connect(self) -> "VSphereClient":
        """Open ONE session. Calling connect() twice does nothing."""
        if self._si is not None:
            return self
        try:
            context = ssl.create_default_context(cafile=self._ca_bundle)  # verifies certs
            self._si = SmartConnect(
                host=self._host,
                port=self._port,
                user=self._username,
                pwd=self._password,
                sslContext=context,
                httpConnectionTimeout=self._timeout,
            )
            self._content = self._si.RetrieveContent()
        except Exception as exc:  # noqa: BLE001 - translated or re-raised
            self._si = None
            translated = translate_exception(exc)
            if translated is None:
                raise
            raise translated from exc
        finally:
            self._password = None  # do not keep the secret in memory longer than needed
        log.info("op=connect outcome=ok host=%s", self._host)
        return self

    def close(self) -> None:
        """Log out. Safe to call more than once."""
        si, self._si, self._content = self._si, None, None
        if si is None:
            return
        try:
            Disconnect(si)
        except Exception as exc:  # noqa: BLE001 - closing must never raise
            log.warning("op=close outcome=ignored_error error=%s", type(exc).__name__)

    def __enter__(self) -> "VSphereClient":
        return self.connect()

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._si is None:
            raise ClientClosedError("client is not connected; call connect() or use 'with'")

    # -- power ----------------------------------------------------------------
    @_operation
    def power_on(self, vm_name: str) -> None:
        """Power on. Already on = no-op."""
        _require_name(vm_name, "vm_name")
        self._ensure_open()
        self._set_power(self._find_vm(vm_name), POWERED_ON)

    @_operation
    def power_off(self, vm_name: str) -> None:
        """Hard power off. Already off = no-op."""
        _require_name(vm_name, "vm_name")
        self._ensure_open()
        self._set_power(self._find_vm(vm_name), POWERED_OFF)

    def _set_power(self, vm: Any, target: str) -> None:
        if vm.runtime.powerState == target:
            return
        try:
            task = vm.PowerOnVM_Task() if target == POWERED_ON else vm.PowerOffVM_Task()
            self._wait(task)
        except vim.fault.InvalidPowerState:
            # Someone else changed the state between our check and our call.
            # If the VM is now where we wanted it, that is success.
            if vm.runtime.powerState != target:
                raise

    # -- delete ---------------------------------------------------------------
    @_operation
    def delete_vm(self, vm_name: str, *, force: bool = False) -> None:
        """Delete a VM and its disks.

        * powered on  -> InvalidPowerStateError, unless force=True (then power off first)
        * orphaned    -> removed from inventory (nothing else can be done)
        * not found   -> VMNotFoundError (so deleting twice raises the second time)
        """
        _require_name(vm_name, "vm_name")
        self._ensure_open()
        vm = self._find_vm(vm_name)
        if vm.runtime.connectionState == "orphaned":
            vm.UnregisterVM()
            return
        if vm.runtime.powerState != POWERED_OFF:
            if not force:
                raise InvalidPowerStateError(
                    f"VM {vm_name!r} is {vm.runtime.powerState}; power it off or use force=True"
                )
            self._set_power(vm, POWERED_OFF)
        self._wait(vm.Destroy_Task())

    # -- clone ----------------------------------------------------------------
    @_operation
    def clone_vm_from_snapshot(
        self,
        source_vm: str,
        snapshot_name: str,
        new_vm_name: str,
        *,
        folder: Optional[str] = None,
        datastore: Optional[str] = None,
        linked: bool = False,
        power_on: bool = False,
    ) -> str:
        """Clone ``source_vm`` as it was at ``snapshot_name``. Returns the new VM's name.

        Args:
            folder: inventory path such as "/DC0/vm/team-a". Default: same folder as the source.
            datastore: datastore name. Default: same as the source.
            linked: linked clone (shares disks with the snapshot) instead of a full copy.
        """
        _require_name(source_vm, "source_vm")
        _require_name(snapshot_name, "snapshot_name")
        _require_name(new_vm_name, "new_vm_name")
        self._ensure_open()

        source = self._find_vm(source_vm)
        snapshot = self._find_snapshot(source, snapshot_name)
        if self._find_vms(new_vm_name):
            raise VMAlreadyExistsError(f"a VM named {new_vm_name!r} already exists")
        target_folder = self._find_folder(folder) if folder else source.parent
        target_datastore = self._find_datastore(datastore) if datastore else None

        location = vim.vm.RelocateSpec()
        if source.resourcePool is not None:
            location.pool = source.resourcePool
        if target_datastore is not None:
            location.datastore = target_datastore
        if linked:
            location.diskMoveType = "createNewChildDiskBacking"
        spec = vim.vm.CloneSpec(
            location=location, snapshot=snapshot, powerOn=power_on, template=False
        )
        self._wait(source.CloneVM_Task(folder=target_folder, name=new_vm_name, spec=spec))
        return new_vm_name

    # -- network interface --------------------------------------------------------
    @_operation
    def change_interface(
        self, vm_name: str, network_name: str, *, nic_label: str = "Network adapter 1"
    ) -> None:
        """Connect an existing network adapter to another network. Works while powered on."""
        _require_name(vm_name, "vm_name")
        _require_name(network_name, "network_name")
        _require_name(nic_label, "nic_label")
        self._ensure_open()

        vm = self._find_vm(vm_name)
        nic = next(
            (
                d
                for d in vm.config.hardware.device
                if isinstance(d, vim.vm.device.VirtualEthernetCard)
                and d.deviceInfo.label == nic_label
            ),
            None,
        )
        if nic is None:
            raise InterfaceNotFoundError(f"VM {vm_name!r} has no adapter {nic_label!r}")
        network = self._find_network(network_name)

        if isinstance(network, vim.dvs.DistributedVirtualPortgroup):
            nic.backing = vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo(
                port=vim.dvs.PortConnection(
                    portgroupKey=network.key,
                    switchUuid=network.config.distributedVirtualSwitch.uuid,
                )
            )
        else:
            nic.backing = vim.vm.device.VirtualEthernetCard.NetworkBackingInfo(
                deviceName=network_name, network=network
            )
        change = vim.vm.device.VirtualDeviceSpec(operation="edit", device=nic)
        self._wait(vm.ReconfigVM_Task(vim.vm.ConfigSpec(deviceChange=[change])))

    # -- guest operations -----------------------------------------------------------
    @_operation
    def download_file(
        self, vm_name: str, guest_path: str, local_path: Path, credentials: GuestCredentials
    ) -> int:
        """Copy a file from inside the guest to ``local_path``. Returns bytes written.

        On failure no (partial) local file is left behind.
        """
        _require_name(vm_name, "vm_name")
        _require_name(guest_path, "guest_path")
        local = Path(local_path)
        self._ensure_open()
        vm = self._find_vm(vm_name)
        self._require_powered_on(vm)

        file_manager = self._content.guestOperationsManager.fileManager
        transfer = file_manager.InitiateFileTransferFromGuest(
            vm, self._guest_auth(credentials), guest_path
        )
        partial = local.with_name(local.name + ".part")
        try:
            with requests.get(
                self._fix_url(transfer.url), stream=True, timeout=self._timeout, verify=self._verify
            ) as response:
                response.raise_for_status()
                written = 0
                with open(partial, "wb") as out:
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        out.write(chunk)
                        written += len(chunk)
            partial.replace(local)
            return written
        finally:
            partial.unlink(missing_ok=True)

    @_operation
    def upload_file(
        self,
        vm_name: str,
        local_path: Path,
        guest_path: str,
        credentials: GuestCredentials,
        *,
        overwrite: bool = False,
    ) -> int:
        """Copy a local file into the guest. Returns bytes sent."""
        _require_name(vm_name, "vm_name")
        _require_name(guest_path, "guest_path")
        local = Path(local_path)
        size = local.stat().st_size  # FileNotFoundError here = caller's mistake, not vSphere's
        self._ensure_open()
        vm = self._find_vm(vm_name)
        self._require_powered_on(vm)

        file_manager = self._content.guestOperationsManager.fileManager
        url = file_manager.InitiateFileTransferToGuest(
            vm,
            self._guest_auth(credentials),
            guest_path,
            vim.vm.guest.FileManager.FileAttributes(),
            size,
            overwrite,
        )
        with open(local, "rb") as handle:
            response = requests.put(
                self._fix_url(url), data=handle, timeout=self._timeout, verify=self._verify
            )
        response.raise_for_status()
        return size

    @_operation
    def run_script(
        self,
        vm_name: str,
        script: str,
        credentials: GuestCredentials,
        *,
        interpreter: str = "/bin/bash",
        timeout: Optional[float] = None,
    ) -> ScriptResult:
        """Run a shell script in the guest and wait for it. A non-zero exit is NOT an error."""
        _require_name(vm_name, "vm_name")
        _require_name(script, "script")
        self._ensure_open()
        vm = self._find_vm(vm_name)
        self._require_powered_on(vm)

        process_manager = self._content.guestOperationsManager.processManager
        auth = self._guest_auth(credentials)
        spec = vim.vm.guest.ProcessManager.ProgramSpec(
            programPath=interpreter, arguments="-c " + shlex.quote(script)
        )
        pid = process_manager.StartProgramInGuest(vm, auth, spec)

        deadline = time.monotonic() + (timeout if timeout is not None else self._timeout)
        while True:
            (process,) = process_manager.ListProcessesInGuest(vm, auth, [pid])
            if process.endTime is not None:
                return ScriptResult(exit_code=process.exitCode)
            if time.monotonic() > deadline:
                try:
                    process_manager.TerminateProcessInGuest(vm, auth, pid)
                except vmodl.MethodFault:
                    log.warning("op=run_script could not terminate pid=%s", pid)
                raise OperationTimeoutError(f"script still running after timeout (pid {pid})")
            time.sleep(POLL_INTERVAL_SECONDS)

    # -- helpers ---------------------------------------------------------------------
    @property
    def _verify(self) -> Any:
        return self._ca_bundle or True

    def _fix_url(self, url: str) -> str:
        """vCenter may return https://*:443/...; '*' means 'the host you connected to'."""
        return url.replace("://*", f"://{self._host}", 1)

    @staticmethod
    def _guest_auth(credentials: GuestCredentials) -> Any:
        return vim.vm.guest.NamePasswordAuthentication(
            username=credentials.username,
            password=credentials.password,
            interactiveSession=False,
        )

    @staticmethod
    def _require_powered_on(vm: Any) -> None:
        if vm.runtime.powerState != POWERED_ON:
            raise InvalidPowerStateError(f"guest operations need a powered-on VM ({vm.name})")

    def _wait(self, task: Any) -> Any:
        """Wait for a vCenter task. Raises the fault on error, OperationTimeoutError on deadline."""
        deadline = time.monotonic() + self._timeout
        while True:
            info = task.info
            if info.state == vim.TaskInfo.State.success:
                return info.result
            if info.state == vim.TaskInfo.State.error:
                raise getattr(info.error, "fault", None) or info.error
            if time.monotonic() > deadline:
                raise OperationTimeoutError(
                    f"task still {info.state} after {self._timeout}s; outcome unknown"
                )
            time.sleep(POLL_INTERVAL_SECONDS)

    def _objects(self, object_type: Any) -> List[Any]:
        view = self._content.viewManager.CreateContainerView(
            self._content.rootFolder, [object_type], True
        )
        try:
            return list(view.view)
        finally:
            view.Destroy()

    def _find_vms(self, name: str) -> List[Any]:
        matches = []
        for vm in self._objects(vim.VirtualMachine):
            try:
                if vm.name == name:
                    matches.append(vm)
            except vmodl.fault.ManagedObjectNotFound:
                continue  # deleted by someone else while we were scanning: not a match
        return matches

    def _find_vm(self, name: str) -> Any:
        matches = self._find_vms(name)
        if not matches:
            raise VMNotFoundError(f"no VM named {name!r}")
        if len(matches) > 1:
            raise AmbiguousNameError(f"{len(matches)} VMs are named {name!r}")
        return matches[0]

    @staticmethod
    def _find_snapshot(vm: Any, name: str) -> Any:
        # rootSnapshot is an empty list when there are none. (Reading vm.snapshot on a VM
        # without snapshots crashes pyVmomi when talking to vcsim; see docs/VCSIM_GAPS.md.)
        if not vm.rootSnapshot:
            raise SnapshotNotFoundError(f"VM {vm.name!r} has no snapshots")
        matches, pending = [], list(vm.snapshot.rootSnapshotList)
        while pending:
            node = pending.pop(0)
            if node.name == name:
                matches.append(node.snapshot)
            pending.extend(node.childSnapshotList)
        if not matches:
            raise SnapshotNotFoundError(f"VM {vm.name!r} has no snapshot {name!r}")
        if len(matches) > 1:
            raise AmbiguousNameError(f"VM {vm.name!r} has {len(matches)} snapshots named {name!r}")
        return matches[0]

    def _find_folder(self, inventory_path: str) -> Any:
        found = self._content.searchIndex.FindByInventoryPath(inventory_path)
        if not isinstance(found, vim.Folder):
            raise FolderNotFoundError(f"no folder at {inventory_path!r}")
        return found

    def _find_datastore(self, name: str) -> Any:
        for datastore in self._objects(vim.Datastore):
            if datastore.name == name:
                return datastore
        raise DatastoreNotFoundError(f"no datastore named {name!r}")

    def _find_network(self, name: str) -> Any:
        matches = [n for n in self._objects(vim.Network) if n.name == name]
        if not matches:
            raise NetworkNotFoundError(f"no network named {name!r}")
        if len(matches) > 1:
            raise AmbiguousNameError(f"{len(matches)} networks are named {name!r}")
        return matches[0]
