"""Orphaned VMs.

An "orphaned" VM is still listed in vCenter, but its host no longer knows it (for example
the host was removed or the VM files were deleted behind vCenter's back). vcsim cannot
create one. So the proxy rewrites every answer to say `connectionState = orphaned`, which
is exactly what the library would see from a real vCenter.

NOTE for the REST migration: this rule edits SOAP XML. A REST backend needs an equivalent
rule on its JSON responses; the test itself (the assertions) stays the same.
"""

import pytest

from support.fault_proxy import rewrite_response

pytestmark = pytest.mark.faults

MAKE_ORPHANED = rewrite_response(
    r"<connectionState>connected</connectionState>",
    "<connectionState>orphaned</connectionState>",
)


def test_deleting_an_orphaned_vm_removes_it_from_the_inventory(proxy, proxied_client, env, vm):
    # ADAPT: what does the real library do with an orphaned VM today? (unregister? raise?)
    client = proxied_client().connect()
    proxy.add_rule(MAKE_ORPHANED)

    client.delete_vm(vm)

    assert not env.inspector.vm_exists(vm)  # the Inspector talks to vcsim directly (no proxy)


def test_deleting_an_orphaned_vm_leaves_other_vms_alone(proxy, proxied_client, env, vm):
    bystander = env.make_vm("bystander")
    client = proxied_client().connect()
    proxy.add_rule(MAKE_ORPHANED)

    client.delete_vm(vm)

    assert env.inspector.vm_exists(bystander)
