"""Start and stop a private vcsim (vCenter simulator) process.

Every test that needs vCenter gets its OWN vcsim. They start in ~100 ms, so we never
share state between tests (no "test B fails because test A left a VM behind").
"""

from __future__ import annotations

import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

from support.certs import Pki

# Test-only values for the SIMULATOR. They are not real credentials.
VCSIM_USERNAME = "vcsim-user"
VCSIM_PASSWORD = "vcsim-test-password"  # noqa: S105

START_TIMEOUT_SECONDS = 15.0


class VcsimStartError(RuntimeError):
    """vcsim did not become ready. The message includes vcsim's own log."""


@dataclass
class VcsimServer:
    """A running simulator. ``host``/``port`` are what the client should connect to."""

    host: str
    port: int
    username: str
    password: str
    ca_bundle: Path
    log_path: Path
    process: "subprocess.Popen[bytes]"

    def log_text(self, max_chars: int = 20_000) -> str:
        """vcsim's own log (last ``max_chars`` characters). Attached to failed tests."""
        try:
            return self.log_path.read_text(errors="replace")[-max_chars:]
        except FileNotFoundError:
            return "<no vcsim log>"

    def stop(self) -> None:
        if self.process.poll() is not None:
            return
        # vcsim runs with -stdinexit: closing its stdin makes it exit cleanly.
        if self.process.stdin:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)


def free_port() -> int:
    """Ask the OS for a currently unused port."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_until_ready(port: int, process: "subprocess.Popen[bytes]") -> bool:
    """True once vcsim accepts TCP connections. (No TLS here: some tests start vcsim with a
    deliberately wrong certificate, and the readiness check must not care.)"""
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def start_vcsim(
    binary: Path,
    pki: Pki,
    work_dir: Path,
    *,
    extra_args: Sequence[str] = (),
    trace: bool = False,
    username: str = VCSIM_USERNAME,
    password: str = VCSIM_PASSWORD,
    attempts: int = 3,
) -> VcsimServer:
    """Start vcsim on a free port with a verifiable TLS certificate.

    ``extra_args`` are passed straight to vcsim, e.g. ``["-method-delay", "PowerOnVM_Task:3000"]``
    (see ``vcsim -h``).
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    last_log = ""
    for _attempt in range(1, attempts + 1):  # a port can be taken between free_port() and start
        port = free_port()
        log_path = work_dir / f"vcsim-{port}.log"
        command: List[str] = [
            str(binary),
            "-l", f"127.0.0.1:{port}",
            "-tlscert", str(pki.server_cert),
            "-tlskey", str(pki.server_key),
            "-username", username,
            "-password", password,
            "-api-version", "8.0.3",
            "-stdinexit",
        ]  # fmt: skip
        if trace:
            command += ["-trace", "-trace-file", str(work_dir / f"vcsim-{port}-soap.log")]
        command += list(extra_args)

        with open(log_path, "wb") as log_file:
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=log_file, stderr=subprocess.STDOUT
            )
        if _wait_until_ready(port, process):
            return VcsimServer(
                host="127.0.0.1",
                port=port,
                username=username,
                password=password,
                ca_bundle=pki.ca_cert,
                log_path=log_path,
                process=process,
            )
        process.kill()
        process.wait(timeout=5)
        last_log = log_path.read_text(errors="replace")
    raise VcsimStartError(f"vcsim did not start after {attempts} attempts. Last log:\n{last_log}")


def find_vcsim_binary(explicit: Optional[str], project_root: Path) -> Path:
    """Resolve the vcsim binary: --vcsim-binary / $VCSIM_BINARY, then .tools/vcsim, then PATH."""
    import shutil

    candidates = [explicit, str(project_root / ".tools" / "vcsim"), shutil.which("vcsim")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise FileNotFoundError(
        "vcsim binary not found. Run scripts/install_vcsim.sh (or: make setup), "
        "or pass --vcsim-binary /path/to/vcsim"
    )
