"""The tests' own, independent view of vCenter.

Rule: when a test wants to know "did the clone really happen?" it asks the Inspector,
NOT the library under test. The Inspector talks to vCenter directly through pyVmomi
and has its own login, so it keeps working after the library switches to REST.

It also builds the starting situation of a test (create a VM, take a snapshot, ...),
so test setup never depends on the code being tested.
"""

from __future__ import annotations

import ssl
import time
from typing import Any, List, Optional

from pyVim.connect import Disconnect, SmartConnect
from pyVmomi import vim


def _wait(task: Any, timeout: float = 60.0) -> Any:
    """Wait for a vCenter task. (pyVim's WaitForTask cannot parse vcsim's task info.)"""
    deadline = time.monotonic() + timeout
    while True:
        info = task.info
        if info.state == vim.TaskInfo.State.success:
            return info.result
        if info.state == vim.TaskInfo.State.error:
            raise getattr(info.error, "fault", None) or info.error
        if time.monotonic() > deadline:
            raise TimeoutError(f"task still {info.state} after {timeout}s")
        time.sleep(0.05)


class Inspector:
    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        ca_bundle: Optional[str],
    ) -> None:
        context = ssl.create_default_context(cafile=ca_bundle)  # TLS verified, always
        self._si = SmartConnect(
            host=host, port=port, user=username, pwd=password, sslContext=context
        )
        self._content = self._si.RetrieveContent()

    def close(self) -> None:
        Disconnect(self._si)

    # ------------------------------------------------------------------ reads
    def _all(self, object_type: Any) -> List[Any]:
        view = self._content.viewManager.CreateContainerView(
            self._content.rootFolder, [object_type], True
        )
        try:
            return list(view.view)
        finally:
            view.Destroy()

    def vm_names(self) -> List[str]:
        return sorted(vm.name for vm in self._all(vim.VirtualMachine))

    def vm_exists(self, name: str) -> bool:
        return name in self.vm_names()

    def _vm(self, name: str) -> Any:
        matches = [vm for vm in self._all(vim.VirtualMachine) if vm.name == name]
        if len(matches) != 1:
            raise LookupError(f"expected exactly one VM named {name!r}, found {len(matches)}")
        return matches[0]

    def power_state(self, name: str) -> str:
        """'poweredOn', 'poweredOff' or 'suspended'."""
        return str(self._vm(name).runtime.powerState)

    def snapshot_names(self, name: str) -> List[str]:
        vm = self._vm(name)
        if not vm.rootSnapshot:  # vm.snapshot itself crashes on vcsim when empty
            return []
        names, pending = [], list(vm.snapshot.rootSnapshotList)
        while pending:
            node = pending.pop(0)
            names.append(node.name)
            pending.extend(node.childSnapshotList)
        return sorted(names)

    def folder_path(self, vm_name: str) -> str:
        """Inventory path of the folder that contains the VM, e.g. '/DC0/vm'."""
        return self._inventory_path(self._vm(vm_name).parent)

    def datastore_names(self, vm_name: str) -> List[str]:
        return sorted(ds.name for ds in self._vm(vm_name).datastore)

    def nic_network(self, vm_name: str, label: str) -> str:
        """Name of the network the given adapter is connected to."""
        for device in self._vm(vm_name).config.hardware.device:
            if isinstance(device, vim.vm.device.VirtualEthernetCard):
                if device.deviceInfo.label != label:
                    continue
                backing = device.backing
                if isinstance(backing, vim.vm.device.VirtualEthernetCard.NetworkBackingInfo):
                    return str(backing.deviceName)
                key = backing.port.portgroupKey  # distributed port group
                for group in self._all(vim.dvs.DistributedVirtualPortgroup):
                    if group.key == key:
                        return str(group.name)
        raise LookupError(f"{vm_name} has no adapter {label!r}")

    def vcenter_version(self) -> str:
        """e.g. '8.0.3'."""
        return str(self._content.about.version)

    def session_count(self) -> int:
        """Open vCenter sessions, including the Inspector's own (always 1)."""
        return len(self._content.sessionManager.sessionList)

    def _inventory_path(self, entity: Any) -> str:
        # Stop at the root folder by identity. Do NOT read root.parent: it is an unset property
        # and reading unset properties crashes pyVmomi against vcsim (docs/VCSIM_GAPS.md).
        root_id = self._content.rootFolder._moId
        parts = []
        while entity._moId != root_id:
            parts.append(entity.name)
            entity = entity.parent
        return "/" + "/".join(reversed(parts))

    # ------------------------------------------------------- building a scenario
    def clone_vm(
        self,
        template_name: str,
        new_name: str,
        *,
        folder_path: Optional[str] = None,
        power_on: bool = False,
    ) -> None:
        template = self._vm(template_name)
        folder = (
            self._content.searchIndex.FindByInventoryPath(folder_path)
            if folder_path
            else template.parent
        )
        location = vim.vm.RelocateSpec(pool=template.resourcePool)
        spec = vim.vm.CloneSpec(location=location, powerOn=power_on, template=False)
        _wait(template.CloneVM_Task(folder=folder, name=new_name, spec=spec))

    def create_snapshot(self, vm_name: str, snapshot_name: str) -> None:
        _wait(
            self._vm(vm_name).CreateSnapshot_Task(
                name=snapshot_name, description="", memory=False, quiesce=False
            )
        )

    def create_folder(self, parent_path: str, name: str) -> str:
        parent = self._content.searchIndex.FindByInventoryPath(parent_path)
        parent.CreateFolder(name)
        return f"{parent_path.rstrip('/')}/{name}"

    def set_power(self, vm_name: str, on: bool) -> None:
        vm = self._vm(vm_name)
        if (vm.runtime.powerState == "poweredOn") == on:
            return
        _wait(vm.PowerOnVM_Task() if on else vm.PowerOffVM_Task())

    def force_delete(self, vm_name: str) -> None:
        """Delete a VM whatever state it is in. Used for cleanup."""
        vm = self._vm(vm_name)
        if vm.runtime.powerState == "poweredOn":
            _wait(vm.PowerOffVM_Task())
        _wait(vm.Destroy_Task())
