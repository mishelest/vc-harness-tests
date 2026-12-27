"""An Environment = "a vCenter the tests can use" (simulator or real lab) plus helpers.

The same contract test runs against both, so the Environment hides the differences:
connection details, which template VM to clone, where to create things.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from typing import Callable, List, Optional

from support.inspector import Inspector
from support.vcsim import VcsimServer


@dataclass(frozen=True)
class Connection:
    """Everything needed to log in to vCenter."""

    host: str
    port: int
    username: str
    password: str
    ca_bundle: Optional[str]


@dataclass(frozen=True)
class Layout:
    """Names of things that exist in this vCenter."""

    vm_folder: str  # inventory path where tests create VMs, e.g. "/DC0/vm"
    template_vm: str  # existing VM that the Inspector clones to create test VMs
    datastore: str
    network_a: str  # a network the template's adapter is on
    network_b: str  # a different network to switch to
    nic_label: str  # label of the VM's first network adapter (differs: vcsim vs real vCenter)
    guest_username: str
    guest_password: str


# Defaults of vcsim's built-in inventory. (Checked in tests/contract/test_environment_sanity.py)
VCSIM_LAYOUT = Layout(
    vm_folder="/DC0/vm",
    template_vm="DC0_H0_VM0",
    datastore="LocalDS_0",
    network_a="DC0_DVPG0",  # the template's adapter starts on this distributed port group
    network_b="VM Network",  # a standard network (so tests cover both backing types)
    nic_label="ethernet-0",  # a real vCenter says "Network adapter 1"
    guest_username="guest-user",
    guest_password="guest-test-password",  # noqa: S106 - simulator only
)


class Environment:
    """Connection + layout + Inspector + automatic cleanup."""

    def __init__(self, kind: str, connection: Connection, layout: Layout) -> None:
        self.kind = kind  # "vcsim" or "lab"
        self.connection = connection
        self.layout = layout
        self.prefix = f"vct-{uuid.uuid4().hex[:6]}-"  # every VM we create starts with this
        self.inspector = Inspector(
            connection.host,
            connection.port,
            connection.username,
            connection.password,
            connection.ca_bundle,
        )
        self._counter = 0
        self._on_close: List[Callable[[], None]] = []

    # ------------------------------------------------------------------ naming
    def vm_name(self, hint: str = "vm") -> str:
        """A unique VM name. Anything starting with ``self.prefix`` is deleted at the end."""
        self._counter += 1
        return f"{self.prefix}{hint}-{self._counter}"

    # ---------------------------------------------------------------- scenarios
    def make_vm(
        self,
        hint: str = "vm",
        *,
        power_on: bool = False,
        snapshots: tuple = (),
        folder_path: Optional[str] = None,
    ) -> str:
        """Create a VM (as a clone of the template) and return its name."""
        name = self.vm_name(hint)
        self.inspector.clone_vm(
            self.layout.template_vm,
            name,
            folder_path=folder_path or self.layout.vm_folder,
            power_on=False,
        )
        for snapshot in snapshots:
            self.inspector.create_snapshot(name, snapshot)
        if power_on:
            self.inspector.set_power(name, True)
        return name

    def nic_network(self, vm_name: str) -> str:
        """Network the VM's first adapter is connected to (read through the Inspector)."""
        return self.inspector.nic_network(vm_name, self.layout.nic_label)

    def make_folder(self, hint: str = "folder") -> str:
        """Create a VM folder and return its inventory path. (Folders are not cleaned up on
        the simulator because it is thrown away; on the lab the sandbox folder is reused.)"""
        return self.inspector.create_folder(self.layout.vm_folder, self.vm_name(hint))

    # ----------------------------------------------------------------- cleanup
    def add_cleanup(self, action: Callable[[], None]) -> None:
        self._on_close.append(action)

    def close(self) -> None:
        """Delete every VM this environment created (safety: only names with our prefix)."""
        for name in self.inspector.vm_names():
            if name.startswith(self.prefix):
                try:
                    self.inspector.force_delete(name)
                except Exception as exc:  # noqa: BLE001 - cleanup must not hide the test result
                    print(f"WARNING: could not clean up VM {name}: {exc}")
        for action in reversed(self._on_close):
            action()
        self.inspector.close()

    # --------------------------------------------------------------- factories
    @classmethod
    def for_vcsim(cls, server: VcsimServer) -> "Environment":
        connection = Connection(
            host=server.host,
            port=server.port,
            username=server.username,
            password=server.password,
            ca_bundle=str(server.ca_bundle),
        )
        return cls("vcsim", connection, VCSIM_LAYOUT)

    @classmethod
    def for_lab(cls) -> "Environment":
        """Read the lab description from environment variables (set as masked CI variables)."""

        def need(name: str) -> str:
            value = os.environ.get(name)
            if not value:
                raise RuntimeError(f"--target lab needs the environment variable {name}")
            return value

        connection = Connection(
            host=need("VSPHERE_LAB_HOST"),
            port=int(os.environ.get("VSPHERE_LAB_PORT", "443")),
            username=need("VSPHERE_LAB_USER"),
            password=need("VSPHERE_LAB_PASSWORD"),
            ca_bundle=os.environ.get("VSPHERE_LAB_CA_BUNDLE") or None,
        )
        layout = Layout(
            vm_folder=need("VSPHERE_LAB_VM_FOLDER"),  # a SANDBOX folder, never a real one
            template_vm=need("VSPHERE_LAB_TEMPLATE_VM"),
            datastore=need("VSPHERE_LAB_DATASTORE"),
            network_a=need("VSPHERE_LAB_NETWORK_A"),
            network_b=need("VSPHERE_LAB_NETWORK_B"),
            nic_label=os.environ.get("VSPHERE_LAB_NIC_LABEL", "Network adapter 1"),
            guest_username=need("VSPHERE_LAB_GUEST_USER"),
            guest_password=need("VSPHERE_LAB_GUEST_PASSWORD"),
        )
        return cls("lab", connection, layout)
