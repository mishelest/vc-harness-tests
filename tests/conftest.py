"""Shared test setup. Read this file top to bottom once; it is the "engine room".

Sections:
  1. Command line options          (--target, --vcsim-binary, --vcsim-trace)
  2. Test selection / auto-marking (which tests run where)
  3. Fixtures                      (vcsim, environment, client, ready-made VMs, fault proxy)
  4. Reporting                     (HTML columns, summary table, vcsim log on failures)
"""

from __future__ import annotations

import importlib.metadata
import os
import platform
from pathlib import Path
from typing import Callable, Iterator, Optional

import pytest

from support import adapter
from support.certs import Pki, make_pki
from support.environment import Environment
from support.fault_proxy import FaultProxy
from support.reporting import render_markdown, render_terminal, summarize, tier_of
from support.vcsim import VcsimServer, find_vcsim_binary, start_vcsim

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = PROJECT_ROOT / "reports"


# =============================================================================
# 1. Command line options
# =============================================================================
def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("vsphere")
    group.addoption(
        "--target",
        choices=["vcsim", "lab"],
        default=os.environ.get("TEST_TARGET", "vcsim"),
        help="Where contract tests run: 'vcsim' (default, simulator) or 'lab' (real vCenter, "
        "configured through VSPHERE_LAB_* environment variables).",
    )
    group.addoption(
        "--vcsim-binary",
        default=os.environ.get("VCSIM_BINARY"),
        help="Path to the vcsim binary (default: .tools/vcsim, then PATH).",
    )
    group.addoption(
        "--vcsim-trace",
        action="store_true",
        help="Make vcsim write every SOAP request/response to a log (very verbose).",
    )


def _target(config: pytest.Config) -> str:
    return str(config.getoption("--target"))


# =============================================================================
# 2. Test selection and automatic markers
# =============================================================================
def pytest_collection_modifyitems(config: pytest.Config, items: list) -> None:
    target = _target(config)
    for item in items:
        tier = tier_of(item.nodeid)
        if tier in {"unit", "contract", "faults", "lab"}:
            item.add_marker(getattr(pytest.mark, tier))  # every test gets its tier marker

        if tier == "lab" and target != "lab":
            item.add_marker(pytest.mark.skip(reason="needs a real lab vCenter: run with --target lab"))
        if tier == "faults" and target == "lab":
            item.add_marker(pytest.mark.skip(reason="fault injection needs the simulator (vcsim)"))

        gap = item.get_closest_marker("vcsim_gap")
        if gap is not None and target == "vcsim":
            reason = gap.args[0] if gap.args else "known vcsim limitation"
            item.add_marker(pytest.mark.skip(reason=f"vcsim gap: {reason}"))


# =============================================================================
# 3. Fixtures
# =============================================================================
@pytest.fixture(scope="session")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    """A throw-away CA + server certificate (TLS stays verified in every test)."""
    return make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture(scope="session")
def vcsim_binary(request: pytest.FixtureRequest) -> Path:
    return find_vcsim_binary(request.config.getoption("--vcsim-binary"), PROJECT_ROOT)


@pytest.fixture
def vcsim_server(
    request: pytest.FixtureRequest, pki: Pki, vcsim_binary: Path, tmp_path: Path
) -> Iterator[VcsimServer]:
    """A private simulator for this one test. Skipped when running on the lab."""
    if _target(request.config) == "lab":
        pytest.skip("this test needs the simulator, but --target lab was given")
    server = start_vcsim(
        vcsim_binary, pki, tmp_path, trace=bool(request.config.getoption("--vcsim-trace"))
    )
    request.node.stash_vcsim_server = server  # lets the report hook attach vcsim's log
    yield server
    server.stop()


@pytest.fixture
def env(request: pytest.FixtureRequest) -> Iterator[Environment]:
    """The vCenter this test talks to (simulator or lab), with automatic cleanup."""
    if _target(request.config) == "lab":
        environment = Environment.for_lab()
    else:
        environment = Environment.for_vcsim(request.getfixturevalue("vcsim_server"))
    try:
        yield environment
    finally:
        environment.close()


ClientFactory = Callable[..., adapter.ClientAdapter]


@pytest.fixture
def make_client(env: Environment) -> Iterator[ClientFactory]:
    """Build a client with custom settings, e.g. ``make_client(password="wrong")``.

    Clients are closed automatically at the end of the test.
    """
    created = []

    def factory(**overrides: object) -> adapter.ClientAdapter:
        settings = dict(
            host=env.connection.host,
            port=env.connection.port,
            username=env.connection.username,
            password=env.connection.password,
            ca_bundle=env.connection.ca_bundle,
            timeout=30.0,
        )
        settings.update(overrides)
        client = adapter.build_client(**settings)  # type: ignore[arg-type]
        created.append(client)
        return client

    yield factory
    for client in created:
        client.close()


@pytest.fixture
def client(make_client: ClientFactory) -> adapter.ClientAdapter:
    """A connected client with default settings. Most tests only need this."""
    return make_client().connect()


# --- ready-made VMs (created through the Inspector, not through the library) ---------
@pytest.fixture
def vm(env: Environment) -> str:
    """Name of a powered-OFF VM."""
    return env.make_vm("vm")


@pytest.fixture
def running_vm(env: Environment) -> str:
    """Name of a powered-ON VM."""
    return env.make_vm("running", power_on=True)


@pytest.fixture
def vm_with_snapshot(env: Environment) -> tuple:
    """(vm name, snapshot name) for a powered-off VM that has one snapshot."""
    name = env.make_vm("snap", snapshots=("snap-1",))
    return name, "snap-1"


@pytest.fixture
def guest(env: Environment) -> tuple:
    """(guest username, guest password) for guest operations."""
    return env.layout.guest_username, env.layout.guest_password


# --- fault injection ------------------------------------------------------------------
@pytest.fixture
def proxy(vcsim_server: VcsimServer, pki: Pki) -> Iterator[FaultProxy]:
    """A FaultProxy in front of the simulator. Add rules with ``proxy.add_rule(...)``."""
    fault_proxy = FaultProxy(
        vcsim_server.host,
        vcsim_server.port,
        cert_file=pki.server_cert,
        key_file=pki.server_key,
        upstream_ca=pki.ca_cert,
    ).start()
    yield fault_proxy
    fault_proxy.stop()


@pytest.fixture
def proxied_client(
    proxy: FaultProxy, env: Environment, make_client: ClientFactory
) -> Callable[..., adapter.ClientAdapter]:
    """Factory for a client that connects THROUGH the fault proxy."""

    def factory(**overrides: object) -> adapter.ClientAdapter:
        return make_client(port=proxy.port, **overrides)

    return factory


# =============================================================================
# 4. Reporting
# =============================================================================
def pytest_configure(config: pytest.Config) -> None:
    """Add run details to the HTML report's "Environment" table."""
    try:
        from pytest_metadata.plugin import metadata_key

        meta = config.stash[metadata_key]
    except (ImportError, KeyError):
        return
    meta["Target"] = _target(config)
    meta["Python"] = platform.python_version()
    meta["pyVmomi"] = importlib.metadata.version("pyvmomi")
    meta["vcsim"] = _vcsim_version(config)
    meta.pop("Packages", None)
    meta.pop("Plugins", None)


def _vcsim_version(config: pytest.Config) -> str:
    """Version recorded by scripts/install_vcsim.sh next to the binary."""
    try:
        binary = find_vcsim_binary(config.getoption("--vcsim-binary"), PROJECT_ROOT)
    except FileNotFoundError:
        return "not installed"
    version_file = binary.parent / "vcsim.version"
    return version_file.read_text().strip() if version_file.exists() else f"{binary} (version unknown)"


def pytest_report_header(config: pytest.Config) -> list:
    return [
        f"target: {_target(config)}   (tiers: unit | contract | faults | lab)",
        f"reports will be written to: {REPORT_DIR.relative_to(PROJECT_ROOT)}/",
    ]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):  # type: ignore[no-untyped-def]
    """When a test fails, attach the simulator's own log to the report."""
    outcome = yield
    report = outcome.get_result()
    server: Optional[VcsimServer] = getattr(item, "stash_vcsim_server", None)
    if report.when == "call" and report.failed and server is not None:
        report.sections.append(("vcsim log (tail)", server.log_text(6000)))


def pytest_html_report_title(report) -> None:  # type: ignore[no-untyped-def]
    report.title = "vSphere client test report"


def pytest_html_results_table_header(cells: list) -> None:
    cells.insert(2, "<th>Tier</th>")


def pytest_html_results_table_row(report, cells: list) -> None:  # type: ignore[no-untyped-def]
    cells.insert(2, f"<td>{tier_of(report.nodeid)}</td>")


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:  # type: ignore[no-untyped-def]
    """Print and save a one-screen summary: what ran, per tier, and why things were skipped."""
    summary = summarize(terminalreporter.stats)
    terminalreporter.section("test summary by tier")
    for line in render_terminal(summary):
        terminalreporter.write_line(line)
    if summary.skip_reasons:
        terminalreporter.write_line("")
        terminalreporter.write_line("skipped because:")
        for reason, count in summary.skip_reasons.most_common():
            terminalreporter.write_line(f"  {count:>3} x {reason}")

    header = {
        "Target": _target(config),
        "Python": platform.python_version(),
        "HTML report": "reports/report.html",
        "JUnit XML": "reports/junit.xml",
        "Coverage": "reports/coverage/index.html",
    }
    REPORT_DIR.mkdir(exist_ok=True)
    (REPORT_DIR / "summary.md").write_text(render_markdown(summary, header))
    terminalreporter.write_line("")
    terminalreporter.write_line("open reports/report.html for details (logs, durations, failures)")
