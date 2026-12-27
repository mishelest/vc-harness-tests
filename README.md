# vSphere client test suite

Tests for the Python library that talks to vSphere (clone VM, delete VM, power on/off,
upload/download files, run scripts in the guest, change network interfaces).

**Why this suite exists:** the library is about to be refactored (correct connection handling, a
transport layer so pyVmomi can later be replaced by REST, Ansible removed). Before touching the
code we pin down *what it does today*, including all the edge cases. After the refactor, any
difference shows up as a red test.

> **Status of this folder:** it ships with a small **stand-in client** (`src/vsphere_client/`) so
> the suite could be built and proven to work. Pointing the suite at the real library is a
> mechanical job described in [`PROMPT_FOR_CLAUDE.md`](PROMPT_FOR_CLAUDE.md). Everything marked
> `ADAPT` in the tests is an expectation that was *guessed* and must be confirmed against the real code.

Contents: [Quick start](#quick-start) · [The four tiers](#the-four-tiers) ·
[Running tests](#running-tests) · [Reading the results](#reading-the-results) ·
[Project layout](#project-layout) · [How a test works](#how-a-test-works) ·
[Adding tests](#adding-tests) · [Markers](#markers) · [Running against the lab](#running-against-the-lab) ·
[CI pipeline](#ci-pipeline-gitlab) · [vcsim notes](#vcsim-notes) · [Troubleshooting](#troubleshooting) · [Glossary](#glossary)

---

## Quick start

```bash
make setup      # once: creates .venv, installs dependencies, downloads the pinned vcsim
make test       # runs everything that works on the simulator (~30 seconds)
make report     # opens reports/report.html in your browser
```

No `make`? The same by hand:

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
scripts/install_vcsim.sh
.venv/bin/python -m pytest -n auto
```

Needs: Python 3.8 or newer, `curl`, `tar`, internet access for the one-time downloads.
No Docker, no vCenter, no admin rights.

## The four tiers

Every test lives in a folder named after its tier. The folder decides how it is marked, where it
runs and how it appears in reports.

| Tier | Folder | Needs | Speed | What it proves |
|---|---|---|---|---|
| **unit** | `tests/unit/` | nothing | ~1 s | Pure logic: error translation table, argument checks, exception family, and tests of the test tooling itself. |
| **contract** | `tests/contract/` | vcsim (or lab) | ~10 s | The library's **public behaviour**: every operation, success and every failure mode, state left behind, concurrency, no secrets in logs, no leaked sessions. |
| **faults** | `tests/faults/` | vcsim + fault proxy | ~10 s | What happens when vCenter or the network misbehaves: timeouts, dropped connections (even after the work was done), permission errors, expired sessions, bad TLS certificates, orphaned VMs. |
| **lab** | `tests/lab/` | real lab vCenter | minutes | Things a simulator can never prove: real VMware Tools, large files, a full VM lifecycle, vCenter version. Skipped unless `--target lab`. |

The *contract* tests are the heart of the suite and can run on **either** target:
`pytest tests/contract` (simulator, default) or `pytest tests/contract --target lab` (real vCenter).
Where the simulator can't do something, the test says so (`vcsim_gap`) and runs on the lab only.

```
                 +-------------------------------+
                 |  your code / Temporal worker  |
                 +---------------+---------------+
                                 |  public API (what tests call)
                 +---------------v---------------+
                 |   the library under test      |   <- tests/support/adapter.py is the ONLY
                 +---------------+---------------+      place that knows its real names
                                 |  SOAP over HTTPS (later: REST)
        faults tier:   +---------v---------+
                       |    fault proxy    |  breaks things on purpose
                       +---------+---------+
                                 |
                 +---------------v---------------+        +--------------------+
   contract tier |    vcsim (private per test)   |   or   | lab vCenter 8.0.3  |
                 +-------------------------------+        +--------------------+
                       ^
                       |  independent look at the result
                 +-----+-----+
                 | Inspector |  (tests/support/inspector.py, own login, own pyVmomi)
                 +-----------+
```

## Running tests

### Everyday commands

| I want to... | Command |
|---|---|
| run everything that works on the simulator | `make test`  (= `pytest -n auto`) |
| only the fast tests | `make unit` |
| only the public-behaviour tests | `make contract` |
| only failure injection | `make faults` |
| run against the real lab | `make lab` (needs `.env.lab`, see [lab](#running-against-the-lab)) |
| check that the tests can actually fail | `make mutation` |
| open the last HTML report | `make report` |

### pytest arguments (use `.venv/bin/python -m pytest ...` or activate the venv)

| Argument | Effect |
|---|---|
| `tests/contract` | run one tier (folder) |
| `tests/contract/test_power.py` | run one file |
| `tests/contract/test_power.py::test_power_cycle` | run one test |
| `-k clone` | run tests whose name contains `clone` (`-k "clone and not linked"`) |
| `-m unit` / `-m "contract and not guest"` | run by marker (see [Markers](#markers)) |
| `-m "not slow"` | skip the slow ones |
| `-n auto` | run in parallel on all CPU cores (safe: every test has its own simulator) |
| `-n 0` | no parallelism; use this when debugging |
| `-x` | stop at the first failure |
| `--lf` | re-run only what failed last time |
| `-v` / `-q` | more / less output |
| `-s` | show `print()` output live |
| `--pdb` | drop into the debugger on failure |
| `--no-cov` | skip coverage (a bit faster) |
| `--collect-only -q` | list the tests without running them |
| **`--target vcsim`** (default) / **`--target lab`** | where *contract* tests run. Also settable with env var `TEST_TARGET`. |
| **`--vcsim-binary PATH`** | use another vcsim binary (also `VCSIM_BINARY`). Default: `.tools/vcsim`, then `PATH`. |
| **`--vcsim-trace`** | make vcsim log every SOAP request/response. Combine with `--basetemp=.tmp-tests -k name` to find the logs in `.tmp-tests/`. |

What each combination runs (`pytest` defaults to the simulator target):

| Command | unit | contract | faults | lab |
|---|---|---|---|---|
| `pytest` | runs | runs (guest tests that need a real guest are skipped) | runs | skipped |
| `pytest --target lab` | runs | runs on the lab (**nothing skipped**) | skipped (needs the simulator) | runs |
| `pytest tests/unit` | runs | – | – | – |

## Reading the results

After **every** run you get:

1. **A table in the terminal**: results per tier, and *why* tests were skipped.

   ```
   TIER      PASS  FAIL  ERROR  SKIP  XFAIL  SECONDS
   contract  79    0     0      15    0      5.2
   faults    22    0     0      0     0      9.3
   lab       0     0     0      4     0      0.0
   unit      96    0     0      0     0      0.0
   TOTAL     197   0     0      19    0      14.5

   skipped because:
      13 x vcsim gap: vcsim does not support guest operations on ordinary VMs
       4 x needs a real lab vCenter: run with --target lab
   ```
2. **`reports/report.html`**: one self-contained file (email it, attach it to a ticket). Environment
   table (target, Python, pyVmomi, vcsim version), a **Tier** column, filter checkboxes
   (failed/passed/skipped), durations, and per test the captured **log output**. For failed tests it
   also contains **vcsim's own log** ("vcsim log (tail)").
3. **`reports/summary.md`**: the same per-tier table as Markdown, plus skip reasons and the 5 slowest tests.
4. **`reports/junit.xml`**: for GitLab's *Tests* tab.
5. **`reports/coverage/index.html`** (and `coverage.xml`): which library lines the tests executed.

Outcome words: **passed** (good) · **failed** (a test's expectation was wrong or the library is
broken) · **error** (the test could not even start, e.g. vcsim missing) · **skipped** (deliberately
not run; the reason is always shown) · **xfail** ("expected failure": a known bug, see
[Markers](#markers)); **xpass** under `strict` turns red: a known bug just got fixed, remove the xfail.

In GitLab see [CI pipeline](#ci-pipeline-gitlab).

## Project layout

```
.
├── README.md                    this file
├── PROMPT_FOR_CLAUDE.md         how to point the suite at the REAL library
├── Makefile                     shortcuts (make help)
├── pyproject.toml               dependencies, pytest settings, marker list, report options
├── .gitlab-ci.yml               the pipeline
├── .env.lab.example             lab settings template (copy to .env.lab, never commit it)
├── docs/
│   ├── VCSIM_GAPS.md            where the simulator differs from real vCenter (read this!)
│   └── TEST_CATALOG.md          every test in plain words (generated: make catalog)
├── scripts/
│   ├── install_vcsim.sh         downloads the pinned vcsim, verifies its checksum
│   ├── mutation_check.py        breaks the library on purpose; the tests must notice
│   └── generate_catalog.py      writes docs/TEST_CATALOG.md
├── src/vsphere_client/          STAND-IN library (replaced by your real one)
└── tests/
    ├── conftest.py              the "engine room": options, fixtures, report hooks
    ├── unit/                    tier 1
    ├── contract/                tier 2 - the heart of the suite
    ├── faults/                  tier 3
    ├── lab/                     tier 4
    └── support/                 test infrastructure (not tests)
        ├── adapter.py           THE ONLY FILE that knows the library's real names
        ├── environment.py       "a vCenter to test against": simulator or lab, + cleanup
        ├── inspector.py         independent read/setup access to vCenter (own pyVmomi login)
        ├── vcsim.py             starts/stops a private simulator per test
        ├── certs.py             throw-away CA so TLS stays verified in tests
        ├── fault_proxy.py       breaks SOAP calls on purpose (delay, drop, fault, rewrite)
        └── reporting.py         builds the per-tier summary
```

## How a test works

Read any file in `tests/contract/`; they all look like this:

```python
def test_clone_creates_a_new_vm(client, env, vm_with_snapshot):
    # GIVEN: a powered-off VM with one snapshot (the fixtures built it for us)
    source, snapshot = vm_with_snapshot
    new_name = env.vm_name("clone")

    # WHEN: we call the library
    result = client.clone_from_snapshot(source, snapshot, new_name)

    # THEN: the library says so AND vCenter agrees (asked through the Inspector)
    assert result == new_name
    assert env.inspector.vm_exists(new_name)
```

Three ideas make the suite refactor-proof:

1. **Tests never import the library.** They import from `support/adapter.py`, which gives them stable names
   (`client.clone_from_snapshot`, `VMNotFoundError`, ...). When the library's real API differs, only the adapter changes.
2. **Results are checked through the Inspector, not through the library.** "Did the VM get deleted?" is asked
   to vCenter directly. So the check still works after the library stops using pyVmomi.
3. **Assertions are about outcomes** (return value, exception type, state in vCenter), never about *how* the library
   achieved it (which calls it made). A refactor may change the "how".

### Fixtures cheat sheet

A *fixture* is something a test receives by naming it as a parameter. Defined in `tests/conftest.py`.

| Fixture | You get | Notes |
|---|---|---|
| `client` | a **connected** library client | closed automatically |
| `make_client(**overrides)` | a function building a client with custom settings | `make_client(password="wrong").connect()`; all clients closed at the end |
| `env` | the vCenter under test: `env.inspector`, `env.layout`, `env.vm_name()`, `env.make_vm()`, `env.make_folder()`, `env.nic_network(vm)` | everything created through `env` is deleted at the end |
| `vm` | name of a **powered-off** VM | |
| `running_vm` | name of a **powered-on** VM | |
| `vm_with_snapshot` | `(vm_name, snapshot_name)` | powered off, one snapshot |
| `guest` | `(guest_user, guest_password)` | guest OS login, not vCenter's |
| `tmp_path` | a private temp folder | built into pytest |
| `vcsim_server` | the private simulator process | skipped on `--target lab` |
| `proxy` | the fault proxy in front of the simulator | add rules, see below |
| `proxied_client(**overrides)` | like `make_client`, but connects **through** the proxy | |

`env.make_vm(hint, power_on=False, snapshots=(), folder_path=None)` builds any starting situation:

```python
vm = env.make_vm("twin", snapshots=("a", "b"), power_on=True)
```

### Fault-proxy rules (`tests/support/fault_proxy.py`)

```python
proxy.add_rule(delay("PowerOnVM_Task", seconds=3))                       # slow vCenter
proxy.add_rule(respond_with_fault("Destroy_Task", "NoPermission", "denied"))  # permission error
proxy.add_rule(drop_connection("Login"))                                 # network dies before the answer
proxy.add_rule(drop_after_forward("CloneVM_Task"))                       # vCenter DID it, answer lost
proxy.add_rule(run_before("PowerOnVM_Task", lambda: env.inspector.set_power(vm, True)))  # a race
proxy.add_rule(rewrite_response("<x>a</x>", "<x>b</x>"))                 # lie about vCenter state
```

Each rule applies once by default (`times=1`), then traffic is normal again. `times=None` = forever.
The first argument is the SOAP method name (`vcsim -trace` or the vSphere API reference shows them).

## Adding tests

### A new test for an existing operation

1. Pick the file in `tests/contract/` for that operation (or `tests/faults/` for failures vcsim can't produce).
2. Copy a neighbouring test. Keep the GIVEN / WHEN / THEN comments.
3. Name it as a sentence: `test_<situation>_<result>` (`test_delete_powered_on_vm_is_refused_by_default`).
4. Assert **two** things for failures: the exception type **and** that nothing was changed in vCenter.
5. Run just that test: `pytest tests/contract/test_power.py::test_my_new_test -n 0 -v`.
6. Run `make catalog` so `docs/TEST_CATALOG.md` lists it.

### Checklist of edge cases for ANY operation

Before calling an operation "tested", it has tests for:

- [ ] success with defaults, and with every optional argument
- [ ] the thing it works on does not exist (VM / snapshot / folder / datastore / network / adapter)
- [ ] two things with the same name (ambiguous), and the target name already taken
- [ ] wrong state (powered on when it must be off, and the reverse); calling it twice
- [ ] **state is unchanged after a failure** (no half-created VM, no half-written file)
- [ ] it does not touch other VMs
- [ ] empty / `None` arguments (unit tier)
- [ ] permission denied; session expired; timeout; connection dropped before/after the work (faults tier)
- [ ] several callers at once on the same and on different objects
- [ ] no passwords in logs or error messages
- [ ] no session left open

### A brand-new operation

1. Add it to `ClientAdapter` in `tests/support/adapter.py` (stable test-facing name).
2. Add rows to the checklist above as tests; add its failure types to `ALL_ERROR_TYPES` if new.
3. Add its low-level errors to `tests/unit/test_error_translation.py` if the backend can raise new kinds.

### A new fault

Add a rule builder to `tests/support/fault_proxy.py` (a function returning a `Rule`) and a test for the
builder in `tests/unit/test_test_tooling.py`. Test tooling gets tests too.

## Markers

A *marker* is a label on a test (`@pytest.mark.xxx`). Use `-m` to select. Registered in `pyproject.toml`
(`--strict-markers` makes a typo an error).

| Marker | Set by | Meaning |
|---|---|---|
| `unit`, `contract`, `faults`, `lab` | **automatic**, from the folder | the tier |
| `guest` | by hand | uses guest operations (needs VMware Tools in the VM) |
| `vcsim_gap("reason")` | by hand | the simulator can't do this: **skipped on vcsim**, runs on `--target lab`. The reason is shown in every report; also add it to `docs/VCSIM_GAPS.md`. |
| `slow` | by hand | takes more than ~5 s (`-m "not slow"` skips them) |
| `quirk` | by hand | pins today's behaviour that is probably a bug. Decide per test: keep, or fix in the refactor. |
| `xfail(strict=True, reason=...)` | by hand | a **known bug**: test describes correct behaviour, currently fails. When the bug is fixed the test "unexpectedly passes", the pipeline goes red, and you delete the marker. Used for the session-leak tests. |

Every skip has a reason; a skip without a reason is a bug in the suite.

**ADAPT comments:** a comment starting `# ADAPT:` marks a spot that was guessed about the library
(an expectation or a name). `grep -rn ADAPT tests scripts` finds them all.

## Running against the lab

Contract tests prove the same behaviour on a real vCenter 8.0.3, including the 13 guest-operation tests
vcsim can't run.

1. Create a **sandbox VM folder** in the lab and a vCenter account with rights **only** there (create/delete
   VMs, power, snapshots, reconfigure, guest operations). Not an administrator. Not production.
2. A template VM with VMware Tools installed and running, whose first adapter is on network A.
3. `cp .env.lab.example .env.lab`, fill it in (it is git-ignored), then `make lab`.
   Equivalent: `set -a; . ./.env.lab; set +a; pytest tests/contract tests/lab --target lab -n 2`.

Safety built in: every VM the tests create has a random `vct-xxxxxx-` prefix; cleanup deletes only VMs with
that prefix. The vCenter login and the guest login are separate settings. Failures to log in never fall back to
another account.

## CI pipeline (GitLab)

`.gitlab-ci.yml`:

| Job | When | Runs | Python |
|---|---|---|---|
| `unit` | every push / MR | `tests/unit` | 3.8 and 3.12 |
| `contract` | every push / MR | `tests/contract` on vcsim | 3.8 and 3.12 |
| `faults` | every push / MR | `tests/faults` on vcsim | 3.8 and 3.12 |
| `lab` | **manual** button + nightly schedule | contract + lab on the real vCenter | 3.12 |
| `runner-probe` | manual | prints what the runner can do (Docker? internet? ) | 3.12 |

Where to look after a run:

* **Pipeline page → Tests tab**: every test with status (from `junit.xml`).
* **A job → Browse artifacts**: `reports/report.html`, `summary.md`, `coverage/index.html`.
* **Job log, last lines**: the per-tier table and skip reasons.
* **Merge request page**: test summary and coverage.

One-time setup for the `lab` job: add the `VSPHERE_LAB_*` variables (names in `.env.lab.example`) in
*Settings → CI/CD → Variables* as **Masked** and **Protected**, and register a runner tagged `lab` that can reach
the lab network. Run `runner-probe` once to learn what your normal runners can do.

## vcsim notes

* vcsim is downloaded as a **binary** at a **pinned version** (`scripts/install_vcsim.sh`), checksum-verified.
  No Docker needed.
* **Every test gets its own vcsim process** on a free port, with TLS (a throw-away CA, so certificate
  verification stays on). They start in ~0.1 s; nothing is shared, so tests can't disturb each other.
* The version is pinned to **v0.52.0** because newer ones break pyVmomi 8.0.3. When you move to the VCF
  SDK's pyVmomi, try a newer vcsim (change `VCSIM_VERSION` in the script **and** `.gitlab-ci.yml`).
* Read [`docs/VCSIM_GAPS.md`](docs/VCSIM_GAPS.md) once. It is short, and it will save you hours.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `vcsim binary not found` | run `make setup` or `scripts/install_vcsim.sh` |
| `vcsim did not start after 3 attempts` | the error includes vcsim's log. Usually a bad certificate path or a port clash; re-run. |
| Many tests fail with `AttributeError ... FaultToleranceState` | wrong vcsim version (>= v0.53 with pyVmomi 8). Re-run `scripts/install_vcsim.sh`. |
| Test hangs, then `Timeout >120s` | a deadlock/network wait. `pytest -n 0 -x -v -k name` to isolate; `--vcsim-trace` to see traffic. |
| A fault test passes but you doubt it | `make mutation`, or temporarily change the rule and watch it fail. |
| `--target lab`: `needs the environment variable ...` | fill `.env.lab` (all names are in `.env.lab.example`). |
| Tests fail only when run in parallel | a test shares state. Every vCenter object must be created through `env.*`. Reproduce with `-n 4 -k name`. |
| pytest says `unknown marker` | add it to `[tool.pytest.ini_options] markers` in `pyproject.toml`. |
| Python 3.8: `No matching distribution for pytest>=8.4` | expected: the suite pins `pytest<8.4`. |

## Glossary

* **vcsim**: a program from the govmomi project that pretends to be a vCenter. Fast, free, disposable.
* **pyVmomi**: the VMware Python SDK that uses the old SOAP protocol. The library uses it today.
* **SOAP / REST**: two ways to talk to vCenter. The refactor prepares the move from SOAP to REST.
* **fixture**: a helper that builds something a test needs (a client, a VM) and cleans it up afterwards.
* **marker**: a label on a test that controls selection and reporting.
* **tier**: one of the four test families (unit, contract, faults, lab).
* **contract test**: tests the library's public promise (what it returns, raises and leaves behind).
* **characterization test**: a test that records what code does *today*, to protect it during a refactor.
* **Inspector**: the tests' own, independent view of vCenter (not the library under test).
* **orphaned VM**: listed in vCenter but its host/files are gone; vCenter can only unregister it.
* **target test**: a test that fails today because of a known bug and should pass after the refactor.
* **xfail**: "expected to fail": a way to keep a known-failing test in the suite without a red pipeline.
