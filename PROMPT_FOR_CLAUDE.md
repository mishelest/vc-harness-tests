# Prompt: connect this test suite to the REAL library

How to use:

1. Copy this whole folder (without `.venv*`, `.tools`, `reports`) next to / into the real repository, or open both
   folders in the same Claude session. Put the library's **source code** in the same workspace.
2. Paste everything inside the fenced block below as the first message.
3. Fill in the three `<...>` placeholders at the top of the prompt.
4. Run Claude in a place where it can execute commands. Do **not** give it lab or production credentials.
   You run the `--target lab` step yourself at the end.

---

````text
You are connecting a pre-built characterization test suite to an existing Python library that wraps
pyVmomi and talks to vCenter. The suite was built against a small STAND-IN client and has been proven
to work against it. Your job is to make it test the REAL library and to record the real behaviour,
without changing the library.

CONTEXT
- Real library: <PATH OR PACKAGE NAME OF THE REAL LIBRARY, e.g. src/mycompany_vsphere>
- Test suite skeleton: <PATH OF THE vsphere-client-tests FOLDER>
- Target repo for the tests: <WHERE THE TESTS SHOULD LIVE, e.g. tests/ in the library repo>
- Today's stack: Python 3.8, pyvmomi 8.x, ansible (used inside clone and delete, via subprocess).
  vCenter in production is 8.0.3. Next: Python 3.12 and the pyvmomi from the VCF SDK.
- WHY: the library is about to be refactored (use SmartConnect correctly, introduce a transport layer so
  pyVmomi can be swapped for REST later, remove Ansible from clone and delete). These tests must pin down
  TODAY's behaviour, including edge cases and today's bugs, so the refactor can be verified against them.

READ FIRST (in this order)
1. README.md of the suite, completely. It explains the tiers, fixtures, markers and how tests are written.
2. docs/VCSIM_GAPS.md. It lists simulator quirks I already found. Do not rediscover them.
3. tests/support/adapter.py, tests/conftest.py, tests/support/environment.py.
4. `grep -rn "ADAPT" tests scripts` - every spot where the stand-in's behaviour was a guess.

HARD RULES
- DO NOT MODIFY THE LIBRARY'S CODE. Only add/modify tests and test infrastructure. If you find a bug, record it
  (see "Found bugs") and tell me; do not fix it.
- Tests assert BEHAVIOUR (return values, exception types, state in vCenter as seen by the Inspector),
  never implementation (which pyVmomi calls were made, mock call counts, private attributes).
  Do not mock pyVmomi inside the contract/faults tiers.
- TLS verification stays ON everywhere. Never use unverified SSL contexts, `disableSslCertValidation`,
  or `verify=False`, not even in tests. The suite generates its own CA; use it.
- No real credentials in any file. Never run anything against a lab or production vCenter yourself.
  Only the simulator (vcsim) is yours to use.
- Do not weaken a test to make it pass. If the real library behaves differently from an expectation,
  CHANGE THE EXPECTATION TO MATCH THE REAL BEHAVIOUR (that is the job: characterization), and record
  that change (see "Recording differences"). If the behaviour looks like a bug, still pin it, tag it, report it.
- Keep the tests simple and readable: GIVEN / WHEN / THEN comments, one behaviour per test, test names as sentences.
  The people maintaining this have not written tests before.
- Must run on Python 3.8 AND 3.12. Keep `pytest<8.4` pinned for 3.8.
- Keep vcsim pinned to the version in scripts/install_vcsim.sh. If the real library's pyVmomi version needs a
  different vcsim version, find the newest compatible one, change it in scripts/install_vcsim.sh AND .gitlab-ci.yml
  AND docs/VCSIM_GAPS.md, and explain why.

STEPS

Step 1 - Install and baseline
  - Copy the suite into <target repo>. Merge (do not overwrite) pyproject.toml: keep the repo's own settings, add the
    `[tool.pytest.ini_options]` block (markers, addopts, filterwarnings), the `test` extra dependencies, and
    `--cov=<real package name>` instead of `--cov=vsphere_client`. Same for `[tool.coverage.*]`.
  - Run `make setup` (or the manual commands in the README) and confirm the suite still passes against the
    STAND-IN before changing anything. Python 3.12 is fine for this step.

Step 2 - Wire up the real library (tests/support/adapter.py ONLY)
  - Replace the stand-in imports with the real library's. Map every exception the real library defines to the
    names the tests use (e.g. `VMNotFoundError = real.VmNotFound`). If the real library has an exception the
    tests lack, add it to adapter.py (re-exported + `ALL_ERROR_TYPES`) and write tests for when it is raised.
    If a test-used exception does not exist in the real library (the real code raises something broader, or a
    raw pyVmomi exception!), alias it to what the real code actually raises and add a comment
    `# ADAPT-RESULT: real library raises X here (no specific type)`.
  - Implement each `ClientAdapter` method by calling the real API. The adapter must stay a thin translation:
    no retries, no catch-and-convert, no "improving" behaviour.
  - Build `build_client(...)` from the real constructor/factory. Check how the real library handles: TLS CA bundle,
    timeouts, credentials. If it has no way to take a CA bundle, tell me; do not disable verification. Instead
    look for a supported way (e.g. SSL_CERT_FILE / REQUESTS_CA_BUNDLE / an ssl context argument) and use that.
  - Set `LIBRARY_LOGGER` to the real logger name.
  - The real "download file / upload file / run script" may combine arguments differently (guest credentials,
    paths, timeouts). Adapt in the adapter, keep the test-facing signature unchanged unless impossible.
    If an operation in the real library does not exist or is shaped very differently, STOP and tell me.
  - If the real library identifies VMs differently (by uuid / moref / inventory path instead of name), STOP and tell
    me before changing the tests; this affects the Inspector and fixtures.

Step 3 - Make the unit tier fit the real code
  - tests/unit/test_error_translation.py and the validation tests in tests/unit/test_errors_and_validation.py
    test stand-in internals. Re-point them at the real library's error-mapping code. Keep the table format
    (left: what the backend raised, right: what the library raises). If the real code has no central mapping,
    keep the cases that can be driven through the public API and delete the rest, with a note in the report.
    Remove tests for things the real library does not do. Add tests for things it does that the suite lacks.
  - Delete src/vsphere_client (the stand-in) and update scripts/mutation_check.py (TARGET_FILE and the snippets)
    to real code locations. Every mutation must still be reported KILLED (`make mutation`).

Step 4 - Run, then characterize
  - Run `pytest -n 4` on Python 3.8 against vcsim. For EACH failure decide which of these it is, and handle it:
      a) test expectation was a guess (see ADAPT comments)  -> change the expectation to the real behaviour,
         keep the `# ADAPT-RESULT:` comment with one sentence ("real library auto-powers-off instead of raising").
      b) real behaviour is clearly a bug (leaks a session, swallows an error, wrong exception, races) -> keep the
         test describing the CORRECT behaviour and mark it
         `@pytest.mark.xfail(strict=True, reason="<what is wrong> - fix in refactor")`.
         Expected here: the session tests in tests/contract/test_session_lifecycle.py (SmartConnect misuse).
         If instead the bug is something callers might depend on today, pin today's behaviour with
         `@pytest.mark.quirk` and ALSO add the strict xfail test for the correct behaviour.
      c) vcsim limitation -> first read docs/VCSIM_GAPS.md. If new: confirm it is the simulator (not the library) by
         reasoning from vcsim's log in the failure report, then mark `@pytest.mark.vcsim_gap("<reason>")` and add
         a row to docs/VCSIM_GAPS.md. Never mark a test as a gap just because it fails.
      d) the suite itself is wrong (flaky, order-dependent, timing) -> fix the test infrastructure, explain.
  - Repeat until `pytest -n 4` is green on 3.8 (xfail/skip are fine, failures are not).
  - Run the whole suite three times in a row; it must be identical each time. Investigate any flakiness: tests must
    be deterministic (no sleeps used as synchronization unless unavoidable; poll with a deadline).
  - Clone and delete use Ansible through a subprocess. Characterize their EXTERNAL behaviour only: return value,
    exceptions raised, vCenter state afterwards, how Ansible failures (non-zero exit, JSON "failed") are
    reported by the library, and what happens when the subprocess times out or Ansible is missing. Add tests under
    tests/contract/ (and tests/faults/ where the proxy can force the failure). Add `# ADAPT-RESULT:` notes for
    Ansible-specific module defaults you rely on (force, wait_for_ip, state names), because the replacement must match.
    Do not call Ansible internals from tests.

Step 5 - Add what the stand-in could not know
  - Read the real library for behaviours the suite does not cover and add tests, each following the existing style:
    every public function, every `raise`, every `except`, every retry/wait/timeout/default argument. For each
    function check the "Checklist of edge cases for ANY operation" in the README. Typical additions: other
    argument combinations, name/uuid handling, folders and resource pools, special characters in names, snapshot
    trees, power-state transitions, behaviour when VMware Tools is not running, partial failure inside clone
    (what is left behind?), behaviour on timeouts, and what the library logs.
  - If the library retries internally, add fault tests with `respond_with_fault(..., times=N)` / `drop_connection`
    that prove how many attempts happen and that the final error is correct. Pin the retry count and the timing
    only as loosely as the library itself defines them.

Step 6 - Verify the suite can fail
  - `make mutation` must report all mutations KILLED. Add at least 3 mutations specific to the real library's riskiest
    code (e.g. connection handling, the clone path, error conversion).
  - `make catalog` to refresh docs/TEST_CATALOG.md.
  - Run on Python 3.12 as well (with the same pyvmomi if that is what the library pins); report the differences.

Step 7 - Write the deliverables
  a) docs/BEHAVIOUR_CATALOG.md - the refactor's checklist. For every public operation: one table of
     "situation -> what happens today" in plain language, sourced from the passing tests; mark each row
     as `contract` (keep after refactor), `quirk` (probably a bug, decide), or `bug` (xfail, should change).
  b) docs/BEHAVIOUR_DIFFERENCES.md - every place where you changed an expectation from the stand-in's guess
     to the real behaviour (test name, old expectation, real behaviour, one-line interpretation).
  c) docs/FOUND_BUGS.md - each bug or risk found in the library: what, how the test shows it, severity guess.
  d) Update docs/VCSIM_GAPS.md with anything new.
  e) A list of the tests that could NOT be validated here (all `vcsim_gap` tests, which need `--target lab`),
     with the exact commands I should run: `cp .env.lab.example .env.lab` ... `make lab`.
  f) A final message with: suite counts per tier (from the terminal summary), number of xfail/quirk/gap
     tests, the three most important findings, anything you were unsure about, and every STOP-and-ask
     question you collected.

DEFINITION OF DONE
- `pytest -n 4` is green on Python 3.8 (and 3.12 if applicable) against vcsim; skips are only `vcsim_gap` / lab.
- `make mutation` reports all mutations killed.
- No `ADAPT:` comment remains unresolved: each was either confirmed (delete the comment) or replaced by an
  `ADAPT-RESULT:` note.
- No library file was modified. `git diff --stat -- <library path>` is empty.
- Documents a-f above exist.

If anything in these instructions contradicts what you find in the code, stop and ask rather than guessing.
````

---

## What to check yourself afterwards

1. `git diff --stat -- <library path>` is empty (the library was not touched).
2. `grep -rn "verify=False\|_create_unverified_context\|disableSslCertValidation" .` finds nothing.
3. Read `docs/BEHAVIOUR_DIFFERENCES.md` first: every line is a place where the stand-in's guess was wrong,
   which is where a refactor could have silently changed behaviour.
4. Run the lab step: `make lab`. Anything failing only there is either a real difference between vcsim and
   vCenter (add to `docs/VCSIM_GAPS.md`) or a library bug (add to `docs/FOUND_BUGS.md`).
5. Tell Claude to re-run `make mutation` after any big change.
