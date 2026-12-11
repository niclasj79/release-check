"""Human-readable Markdown (GitHub PR / Step Summary) and JSON formatters."""
from __future__ import annotations

from typing import Any

_VERDICT_BADGE = {
    "GO": "🟢 **GO**",
    "HOLD": "🟡 **HOLD**",
    "NO_GO": "🔴 **NO_GO**",
}


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    label = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {label}"


def _evidence_state(report: dict[str, Any], name: str) -> str:
    # Older reports do not establish that a zero-hit rule was actually checked.
    return report.get("evidence_states", {}).get(
        name, "FAIL" if report["checks"][name]["count"] else "UNKNOWN"
    )


def _evidence_lines(report: dict[str, Any], *, markdown: bool = False) -> list[str]:
    lines = ["### Evidence checked / not checked" if markdown else "Evidence checked / not checked", ""]
    checked = [name for name in report["checks"] if _evidence_state(report, name) != "UNKNOWN"]
    missing = [name for name in report["checks"] if _evidence_state(report, name) == "UNKNOWN"]
    lines.append("Evidence checked:" + ("" if checked else " none"))
    for name in checked:
        lines.append(f"- {name}: {_evidence_state(report, name)}")
    lines.append("")
    lines.append("Evidence not checked:" + ("" if missing else " none"))
    for name in missing:
        data = report["checks"][name]
        reason = data.get("not_checked_reason", "evidence sufficiency was not recorded")
        count = f"; {data['count']} {data['count_label']}" if data.get("count_label") else ""
        lines.append(f"- {name}: UNKNOWN ({reason}{count})")
    lines.append("")
    if report.get("strict_evidence"):
        lines.append("Strict evidence: missing required evidence imposes at least HOLD.")
    elif missing:
        lines.append("Advisory: missing evidence does not change the verdict.")
    return lines


def format_check_text(report: dict[str, Any]) -> str:
    """Render a report with missing evidence ahead of confirmed hazards."""
    lines = [
        f"Release Check [{report['release_id']}]: {report['verdict']} "
        f"(backend={report['backend']}, digest={report['graph_digest'][:23]}...)",
        "",
        *_evidence_lines(report),
        "",
        "Hazards:",
    ]
    triggered = False
    for name, count in report["summary"].items():
        if count:
            triggered = True
            check = report["checks"][name]
            label = check.get("count_label")
            note = f" [{label}]" if label else ""
            lines.append(f"  - {name}: {count}{note} ({check['severity']})")
    review = report.get("checks", {}).get("superseded_references", {}).get("review_count", 0)
    if review:
        lines.append(f"  Review candidates (no verdict effect): {review} superseded-decision citations to check by hand")
    if not triggered:
        lines.append("  None found in the evidence checked.")
    return "\n".join(lines) + "\n"


def format_check_markdown(
    report: dict[str, Any],
    *,
    receipt_key_id: str | None = None,
) -> str:
    """Render a release-check-report/1 payload as GitHub-flavored Markdown."""
    verdict = str(report["verdict"])
    badge = _VERDICT_BADGE.get(verdict, f"**{verdict}**")
    lines = [
        f"## Release Check: {badge} — `{report['release_id']}`",
        "",
        f"- **Backend:** `{report['backend']}` · **Replay:** `{report['replay']}`",
        f"- **Graph digest:** `{report['graph_digest']}`",
    ]
    if receipt_key_id:
        lines.append(f"- **Signed receipt key:** `{receipt_key_id}` (verifiable offline via `release-check verify` or `verify.html`)")

    br = report.get("blast_radius") or {}
    lines.extend(
        [
            "",
            *_evidence_lines(report, markdown=True),
            "",
            f"- **Blast radius:** {_plural(int(br.get('commits', 0)), 'commit')} · "
            f"{_plural(int(br.get('files', 0)), 'file')} · "
            f"{_plural(int(br.get('symbols', 0)), 'symbol')} · "
            f"{_plural(int(br.get('findings', 0)), 'finding')} · "
            f"{_plural(int(br.get('decisions', 0)), 'decision')} · "
            f"{_plural(int(br.get('doc_claims', 0)), 'doc claim')} · "
            f"{_plural(int(br.get('test_suites', 0)), 'test suite')} · "
            f"{_plural(int(br.get('artifacts', 0)), 'artifact')}",
            "",
            "| Check | Severity | Hits |",
            "|---|---|---:|",
        ]
    )
    for name, count in report["summary"].items():
        sev = report["checks"][name]["severity"]
        state = _evidence_state(report, name)
        if state == "UNKNOWN":
            data = report["checks"][name]
            label = f"; {count} {data['count_label']}" if data.get("count_label") else ""
            hits = f"NOT CHECKED (UNKNOWN){label}"
        else:
            marker = "⚠️" if state == "FAIL" else "✅"
            hits = f"{marker} {count}"
        lines.append(f"| `{name}` | `{sev}` | {hits} |")

    triggered = [(n, d) for n, d in report["checks"].items() if _evidence_state(report, n) == "FAIL"]
    if triggered:
        lines.append("")
        lines.append("### Multi-Hop Evidence Paths")
        for name, data in triggered:
            lines.append("")
            lines.append(f"<details open><summary><strong>{name}</strong> ({data['severity']}, {data['count']})</summary>")
            lines.append("")
            for hit in data["hits"]:
                path_str = " -> ".join(hit.get("path") or [])
                detail = (
                    hit.get("title")
                    or hit.get("claim_text")
                    or hit.get("artifact_name")
                    or hit.get("file_path")
                    or ""
                )
                suffix = f" — {detail}" if detail else ""
                lines.append(f"- `{path_str}`{suffix}")
            lines.append("")
            lines.append("</details>")
    return "\n".join(lines) + "\n"


def format_what_if_markdown(result: dict[str, Any]) -> str:
    """Render a release-check-what-if/1 payload as GitHub-flavored Markdown."""
    vb = _VERDICT_BADGE.get(result["verdict_before"], result["verdict_before"])
    va = _VERDICT_BADGE.get(result["verdict_after"], result["verdict_after"])
    lines = [
        f"## Release Check What-If: {vb} → {va} — `{result['release_id']}`",
        "",
        f"- **Backend:** `{result['backend']}` (transactional simulation; source `.rl` unmodified)",
        "- **Hypothetical mutations:**",
    ]
    for mut in result["mutations"]:
        lines.append(f"  - `{mut['op']}`: `{mut['target']}`")
    lines.extend(["", "| Check | Before | After | Delta |", "|---|---:|---:|---:|"])
    for name, delta in result["summary_delta"].items():
        sign = "+" if delta > 0 else ""
        lines.append(
            f"| `{name}` | {result['summary_before'][name]} | "
            f"{result['summary_after'][name]} | {sign}{delta} |"
        )
    if result["introduced_hits"]:
        lines.extend(["", "### Newly Introduced Hazards"])
        for cname, hits in result["introduced_hits"].items():
            for h in hits:
                lines.append(f"- **`{cname}`:** `{' -> '.join(h.get('path') or [])}`")
    if result["resolved_hits"]:
        lines.extend(["", "### Resolved Hazards"])
        for cname, hits in result["resolved_hits"].items():
            for h in hits:
                lines.append(f"- **`{cname}`:** `{' -> '.join(h.get('path') or [])}`")
    return "\n".join(lines) + "\n"


def format_diff_markdown(result: dict[str, Any]) -> str:
    """Render a release-check-diff/1 payload as GitHub-flavored Markdown."""
    vb = _VERDICT_BADGE.get(result["verdict_before"], result["verdict_before"])
    va = _VERDICT_BADGE.get(result["verdict_after"], result["verdict_after"])
    lines = [
        f"## Release Check Diff: `{result['before_release_id']}` → `{result['after_release_id']}`",
        "",
        f"- **Verdict transition:** {vb} → {va} (`backend={result['backend']}`)",
        "",
        "| Check | Before | After | Delta |",
        "|---|---:|---:|---:|",
    ]
    for name, delta in result["summary_delta"].items():
        sign = "+" if delta > 0 else ""
        lines.append(
            f"| `{name}` | {result['summary_before'][name]} | "
            f"{result['summary_after'][name]} | {sign}{delta} |"
        )
    if result["resolved"]:
        lines.extend(["", "### Resolved Since Baseline"])
        for cname, hits in result["resolved"].items():
            for h in hits:
                lines.append(f"- ✅ **`{cname}`:** `{' -> '.join(h.get('path') or [])}`")
    if result["introduced"]:
        lines.extend(["", "### Newly Introduced"])
        for cname, hits in result["introduced"].items():
            for h in hits:
                lines.append(f"- ⚠️ **`{cname}`:** `{' -> '.join(h.get('path') or [])}`")
    return "\n".join(lines) + "\n"
