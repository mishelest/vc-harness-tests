"""Several operations at the same time.

Temporal workers run many activities in parallel, so the library must survive that:
one shared client used from several threads, and several clients side by side.

Rule of thumb for these tests: when two callers race for the same thing, exactly one
may win and the others must get a clear library error, never a crash or a hang.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from support.adapter import (
    TaskFailedError,
    VMAlreadyExistsError,
    VMNotFoundError,
    VSphereError,
)

pytestmark = pytest.mark.contract

WORKERS = 5


def run_in_parallel(functions):
    """Run callables at the same time. Returns a list of ('ok', value) or ('error', exception)."""

    def attempt(function):
        try:
            return "ok", function()
        except Exception as exc:  # noqa: BLE001 - we want to inspect every failure
            return "error", exc

    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        return list(pool.map(attempt, functions))


def test_parallel_clones_with_different_names_all_succeed(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    names = [env.vm_name(f"par{i}") for i in range(WORKERS)]

    results = run_in_parallel(
        [lambda n=n: client.clone_from_snapshot(source, snapshot, n) for n in names]
    )

    assert [kind for kind, _ in results] == ["ok"] * WORKERS
    assert set(names) <= set(env.inspector.vm_names())


def test_parallel_clones_with_the_same_name_only_one_wins(client, env, vm_with_snapshot):
    source, snapshot = vm_with_snapshot
    name = env.vm_name("race")

    results = run_in_parallel([lambda: client.clone_from_snapshot(source, snapshot, name)] * 3)

    winners = [r for kind, r in results if kind == "ok"]
    losers = [r for kind, r in results if kind == "error"]
    assert len(winners) == 1
    # ADAPT: the loser's exception type depends on where the race is lost
    # (our own name check, or vCenter's duplicate-name fault).
    assert all(isinstance(e, (VMAlreadyExistsError, TaskFailedError)) for e in losers), losers
    assert env.inspector.vm_names().count(name) == 1  # never two VMs with the same name


def test_parallel_power_on_of_the_same_vm_all_succeed(client, env, vm):
    results = run_in_parallel([lambda: client.power_on(vm)] * WORKERS)

    assert [kind for kind, _ in results] == ["ok"] * WORKERS, results
    assert env.inspector.power_state(vm) == "poweredOn"


def test_parallel_deletes_of_different_vms(client, env):
    names = [env.make_vm(f"del{i}") for i in range(WORKERS)]

    results = run_in_parallel([lambda n=n: client.delete_vm(n) for n in names])

    assert [kind for kind, _ in results] == ["ok"] * WORKERS
    assert not set(names) & set(env.inspector.vm_names())


def test_parallel_deletes_of_the_same_vm_only_one_wins(client, env, vm):
    results = run_in_parallel([lambda: client.delete_vm(vm)] * 3)

    winners = [r for kind, r in results if kind == "ok"]
    losers = [r for kind, r in results if kind == "error"]
    assert len(winners) == 1
    # Losers get a library error (not a raw pyVmomi one). ADAPT: which one exactly.
    assert all(isinstance(e, (VMNotFoundError, TaskFailedError)) for e in losers), losers
    assert all(isinstance(e, VSphereError) for e in losers)
    assert not env.inspector.vm_exists(vm)


def test_separate_clients_work_side_by_side(make_client, env):
    vms = [env.make_vm(f"side{i}") for i in range(WORKERS)]
    clients = [make_client().connect() for _ in range(WORKERS)]

    results = run_in_parallel([lambda c=c, v=v: c.power_on(v) for c, v in zip(clients, vms)])

    assert [kind for kind, _ in results] == ["ok"] * WORKERS
    assert all(env.inspector.power_state(v) == "poweredOn" for v in vms)
