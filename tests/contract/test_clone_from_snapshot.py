"""clone_from_snapshot: happy paths first, then every way it can go wrong."""

import pytest

from support.adapter import (
    AmbiguousNameError,
    DatastoreNotFoundError,
    FolderNotFoundError,
    SnapshotNotFoundError,
    VMAlreadyExistsError,
    VMNotFoundError,
)

pytestmark = pytest.mark.contract


# ------------------------------------------------------------------ happy paths
def test_clone_creates_a_new_vm(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("clone")

    result = client.clone_from_snapshot(source, snapshot, new_name)

    assert result == new_name  # returns the new VM's name
    assert env.inspector.vm_exists(new_name)


def test_clone_is_powered_off_by_default(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("clone")

    client.clone_from_snapshot(source, snapshot, new_name)

    assert env.inspector.power_state(new_name) == "poweredOff"


@pytest.mark.vcsim_gap("vcsim ignores CloneSpec.powerOn (the clone stays powered off)")
def test_clone_can_be_powered_on_immediately(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("clone")

    client.clone_from_snapshot(source, snapshot, new_name, power_on=True)

    assert env.inspector.power_state(new_name) == "poweredOn"


def test_clone_lands_in_the_same_folder_as_the_source_by_default(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("clone")

    client.clone_from_snapshot(source, snapshot, new_name)

    assert env.inspector.folder_path(new_name) == env.inspector.folder_path(source)


def test_clone_into_another_folder(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    target_folder = env.make_folder("target")
    new_name = env.vm_name("clone")

    client.clone_from_snapshot(source, snapshot, new_name, folder=target_folder)

    assert env.inspector.folder_path(new_name) == target_folder


def test_clone_onto_a_named_datastore(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("clone")

    client.clone_from_snapshot(source, snapshot, new_name, datastore=env.layout.datastore)

    assert env.inspector.datastore_names(new_name) == [env.layout.datastore]


def test_linked_clone(client, env, vm_with_snapshot):
    """vcsim accepts the request but does not model shared disks, so we can only check that
    the clone exists. Run with --target lab to see real linked-clone behaviour."""
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("linked")

    client.clone_from_snapshot(source, snapshot, new_name, linked=True)

    assert env.inspector.vm_exists(new_name)


def test_clone_does_not_change_the_source(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    vms_before = env.inspector.vm_names()

    client.clone_from_snapshot(source, snapshot, env.vm_name("clone"))

    assert env.inspector.power_state(source) == "poweredOff"
    assert env.inspector.snapshot_names(source) == [snapshot]
    assert set(vms_before) <= set(env.inspector.vm_names())  # nothing disappeared


def test_clone_works_while_the_source_is_running(client, env):
    source = env.make_vm("src", snapshots=("s1",), power_on=True)
    new_name = env.vm_name("clone")

    client.clone_from_snapshot(source, "s1", new_name)

    assert env.inspector.vm_exists(new_name)
    assert env.inspector.power_state(source) == "poweredOn"  # source untouched


def test_clone_from_a_nested_snapshot(client, env):
    """Snapshots form a tree: 'child' lives below 'parent'. We must find it anyway."""
    source = env.make_vm("src", snapshots=("parent", "child"))
    new_name = env.vm_name("clone")

    client.clone_from_snapshot(source, "child", new_name)

    assert env.inspector.vm_exists(new_name)


# ------------------------------------------------------------------ failure cases
def test_missing_source_vm_raises(client, env):
    with pytest.raises(VMNotFoundError):
        client.clone_from_snapshot("no-such-vm", "snap", env.vm_name("clone"))


def test_missing_snapshot_raises(client, env, vm_with_snapshot):
    source, _ = vm_with_snapshot
    with pytest.raises(SnapshotNotFoundError):
        client.clone_from_snapshot(source, "no-such-snapshot", env.vm_name("clone"))


def test_vm_without_any_snapshot_raises(client, env, vm):
    with pytest.raises(SnapshotNotFoundError):
        client.clone_from_snapshot(vm, "snap-1", env.vm_name("clone"))


def test_existing_target_name_raises_and_leaves_that_vm_alone(client, env, vm_with_snapshot, running_vm):
    source, snapshot = vm_with_snapshot
    # GIVEN a different VM already has the name we want
    with pytest.raises(VMAlreadyExistsError):
        client.clone_from_snapshot(source, snapshot, running_vm)
    # THEN that VM is untouched
    assert env.inspector.power_state(running_vm) == "poweredOn"


def test_missing_folder_raises(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    with pytest.raises(FolderNotFoundError):
        client.clone_from_snapshot(
            source, snapshot, env.vm_name("clone"), folder=env.layout.vm_folder + "/no-such-folder"
        )


def test_missing_datastore_raises(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    with pytest.raises(DatastoreNotFoundError):
        client.clone_from_snapshot(source, snapshot, env.vm_name("clone"), datastore="no-such-ds")


def test_failed_clone_leaves_nothing_behind(client, env, vm_with_snapshot):
    source, _ = vm_with_snapshot
    new_name = env.vm_name("clone")
    vms_before = env.inspector.vm_names()

    with pytest.raises(SnapshotNotFoundError):
        client.clone_from_snapshot(source, "no-such-snapshot", new_name)

    assert env.inspector.vm_names() == vms_before


def test_two_snapshots_with_the_same_name_are_ambiguous(client, env):
    source = env.make_vm("src", snapshots=("twin", "twin"))
    with pytest.raises(AmbiguousNameError):
        client.clone_from_snapshot(source, "twin", env.vm_name("clone"))


def test_two_source_vms_with_the_same_name_are_ambiguous(client, env):
    # GIVEN two VMs with the same name in two different folders (vCenter allows that)
    source = env.make_vm("twin")
    other_folder = env.make_folder("other")
    env.inspector.clone_vm(env.layout.template_vm, source, folder_path=other_folder)
    # THEN the library refuses to guess
    with pytest.raises(AmbiguousNameError):
        client.clone_from_snapshot(source, "snap", env.vm_name("clone"))
