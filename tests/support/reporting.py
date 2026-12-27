"""Turns pytest's raw results into a table a human can read in 10 seconds.

Used by conftest.py to print the summary at the end of every run and to write
reports/summary.md (which the GitLab pipeline keeps as an artifact).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Sequence

OUTCOMES = ("passed", "failed", "error", "skipped", "xfailed", "xpassed")

# What each tier means, shown in the report so nobody has to guess.
TIER_DESCRIPTIONS: Dict[str, str] = {
    "unit": "pure logic, no network (milliseconds)",
    "contract": "public API behaviour on vcsim (or the lab with --target lab)",
    "faults": "failure injection: timeouts, dropped connections, permission errors",
    "lab": "needs a real lab vCenter (skipped unless --target lab)",
}


def tier_of(nodeid: str) -> str:
    """'tests/contract/test_x.py::test_y' -> 'contract'."""
    parts = nodeid.split("::")[0].split("/")
    return parts[1] if len(parts) > 2 and parts[0] == "tests" else "other"


@dataclass
class Summary:
    per_tier: Dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    seconds: Dict[str, float] = field(default_factory=lambda: defaultdict(float))
    skip_reasons: Counter = field(default_factory=Counter)
    slowest: List[tuple] = field(default_factory=list)  # (seconds, nodeid)
    warnings: int = 0

    @property
    def total(self) -> Counter:
        combined: Counter = Counter()
        for counts in self.per_tier.values():
            combined.update(counts)
        return combined


def _skip_reason(report: Any) -> str:
    longrepr = getattr(report, "longrepr", None)
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        return str(longrepr[2]).replace("Skipped: ", "", 1)
    return "skipped"


def summarize(stats: Mapping[str, Sequence[Any]]) -> Summary:
    """``stats`` is ``terminalreporter.stats`` from pytest."""
    summary = Summary()
    for outcome in OUTCOMES:
        for report in stats.get(outcome, []):
            tier = tier_of(report.nodeid)
            summary.per_tier[tier][outcome] += 1
            summary.seconds[tier] += getattr(report, "duration", 0.0)
            if outcome == "skipped":
                summary.skip_reasons[_skip_reason(report)] += 1
            if outcome in ("passed", "failed", "xfailed", "xpassed"):
                summary.slowest.append((getattr(report, "duration", 0.0), report.nodeid))
    summary.slowest = sorted(summary.slowest, reverse=True)[:5]
    summary.warnings = len(stats.get("warnings", []))
    return summary


def render_markdown(summary: Summary, header: Mapping[str, str]) -> str:
    lines = ["# Test run summary", ""]
    for key, value in header.items():
        lines.append(f"- **{key}**: {value}")
    lines += ["", "| Tier | What it tests | Passed | Failed | Error | Skipped | XFail | Time (s) |"]
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for tier in sorted(summary.per_tier):
        c = summary.per_tier[tier]
        xfail = c["xfailed"] + c["xpassed"]
        lines.append(
            f"| {tier} | {TIER_DESCRIPTIONS.get(tier, '')} | {c['passed']} | {c['failed']} | "
            f"{c['error']} | {c['skipped']} | {xfail} | {summary.seconds[tier]:.1f} |"
        )
    total = summary.total
    lines.append(
        f"| **total** | | {total['passed']} | {total['failed']} | {total['error']} | "
        f"{total['skipped']} | {total['xfailed'] + total['xpassed']} | "
        f"{sum(summary.seconds.values()):.1f} |"
    )
    lines += ["", f"Warnings: {summary.warnings}", ""]
    if summary.skip_reasons:
        lines += ["## Why tests were skipped", "", "| Count | Reason |", "|---:|---|"]
        lines += [f"| {n} | {why} |" for why, n in summary.skip_reasons.most_common()]
        lines.append("")
    if summary.slowest:
        lines += ["## Slowest tests", "", "| Seconds | Test |", "|---:|---|"]
        lines += [f"| {sec:.2f} | `{node}` |" for sec, node in summary.slowest]
        lines.append("")
    return "\n".join(lines)


def render_terminal(summary: Summary) -> List[str]:
    """The same table as plain text for the console."""
    rows = [("TIER", "PASS", "FAIL", "ERROR", "SKIP", "XFAIL", "SECONDS")]
    for tier in sorted(summary.per_tier):
        c = summary.per_tier[tier]
        rows.append(
            (
                tier,
                str(c["passed"]),
                str(c["failed"]),
                str(c["error"]),
                str(c["skipped"]),
                str(c["xfailed"] + c["xpassed"]),
                f"{summary.seconds[tier]:.1f}",
            )
        )
    t = summary.total
    rows.append(
        (
            "TOTAL",
            str(t["passed"]),
            str(t["failed"]),
            str(t["error"]),
            str(t["skipped"]),
            str(t["xfailed"] + t["xpassed"]),
            f"{sum(summary.seconds.values()):.1f}",
        )
    )
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) for row in rows]
