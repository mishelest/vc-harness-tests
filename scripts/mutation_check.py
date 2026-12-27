#!/usr/bin/env python3
"""Does the test suite notice when the library is broken?

A test suite that has never failed proves nothing. This script breaks the library on purpose,
one way at a time, runs the tests, and reports whether they went red. Every mutation MUST be
caught ("KILLED"). A "SURVIVED" line means a missing test.

Usage:   python scripts/mutation_check.py             (takes about a minute)
Edit MUTATIONS below to add your own. The library file is restored afterwards, always.

ADAPT: when you point the suite at the real library, change TARGET_FILE and the snippets.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET_FILE = ROOT / "src" / "vsphere_client" / "client.py"

# (name, text to find in the library, text to put there instead, tests that must notice)
MUTATIONS = [
    (
        "leak the session (close() forgets to log out)",
        "            Disconnect(si)\n",
        "            pass\n",
        "tests/contract/test_session_lifecycle.py tests/contract/test_connection.py",
    ),
    (
        "disable TLS verification",
        "context = ssl.create_default_context(cafile=self._ca_bundle)  # verifies certs",
        "context = ssl._create_unverified_context()",
        "tests/faults/test_tls.py",
    ),
    (
        "log the vCenter password",
        'log.info("op=connect outcome=ok host=%s", self._host)',
        'log.info("op=connect outcome=ok host=%s pwd=%s", self._host, self._password_for_log)',
        "tests/contract/test_security.py",
    ),
    (
        "delete powered-on VMs without asking for force",
        "            if not force:\n                raise InvalidPowerStateError(",
        "            if False:\n                raise InvalidPowerStateError(",
        "tests/contract/test_delete_vm.py",
    ),
    (
        "forget to reconcile when someone else changed the power state",
        "            if vm.runtime.powerState != target:\n                raise",
        "            raise",
        "tests/faults/test_permissions_and_sessions.py",
    ),
    (
        "clone ignores the snapshot name check (never raises SnapshotNotFoundError)",
        'raise SnapshotNotFoundError(f"VM {vm.name!r} has no snapshot {name!r}")',
        "return None",
        "tests/contract/test_clone_from_snapshot.py",
    ),
    (
        "translate timeouts as connection errors",
        "if isinstance(exc, (socket.timeout, requests.Timeout)):",
        "if False:",
        "tests/unit/test_error_translation.py tests/faults/test_timeouts.py",
    ),
]


def run_tests(paths: str) -> int:
    """pytest exit code: 0 = tests pass, 1 = some test failed, anything else = pytest itself broke."""
    command = [
        sys.executable, "-m", "pytest", *paths.split(),
        "-q", "--no-cov", "-p", "no:cacheprovider", "-n", "4",
        "--html=/dev/null", "--junitxml=/dev/null",
    ]  # fmt: skip
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode not in (0, 1):  # pytest itself broke: show why
        print("\n".join((result.stdout + result.stderr).splitlines()[-12:]))
    return result.returncode


def main() -> int:
    original = TARGET_FILE.read_text()
    backup = TARGET_FILE.with_suffix(".py.orig")
    shutil.copy(TARGET_FILE, backup)
    survived = 0
    try:
        for name, find, replace, tests in MUTATIONS:
            if find not in original:
                print(f"SKIPPED   {name}  (snippet not found: update MUTATIONS)")
                survived += 1
                continue
            mutated = original.replace(find, replace, 1)
            if "_password_for_log" in replace:  # keep the mutated file importable
                mutated = mutated.replace(
                    "class VSphereClient:", "class VSphereClient:\n    _password_for_log = None", 1
                )
                mutated = mutated.replace(
                    "        finally:\n            self._password = None  # do not keep",
                    "        finally:\n            self._password_for_log = self._password\n            self._password = None  # do not keep",
                    1,
                )
            TARGET_FILE.write_text(mutated)
            code = run_tests(tests)
            if code == 0:
                print(f"SURVIVED  {name}   <-- the tests did NOT notice")
                survived += 1
            elif code == 1:
                print(f"KILLED    {name}")
            else:  # e.g. the mutated library no longer imports: that proves nothing
                print(f"INVALID   {name}   (pytest exit code {code}: the mutation broke more than intended)")
                survived += 1
    finally:
        TARGET_FILE.write_text(original)
        backup.unlink(missing_ok=True)
    print(f"\n{len(MUTATIONS) - survived}/{len(MUTATIONS)} mutations caught")
    return 1 if survived else 0


if __name__ == "__main__":
    raise SystemExit(main())
