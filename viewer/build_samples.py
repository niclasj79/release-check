#!/usr/bin/env python3
"""Regenerate the signed samples embedded in viewer/index.html.

Every sample is evaluated from the current build (demo/*.rl) or, for the real
relatedb/relate run, trimmed from a saved report, then signed with the public
DEMO key (demo/receipts/DEMO-private-key.pem) through release_check's own
receipt functions. The script rewrites the ``embeddedSamples`` JSON block in
viewer/index.html in place and is idempotent (fixed signing time, deterministic
Ed25519, sorted keys).

Usage, from the repository root:
    PYTHONPATH=src python viewer/build_samples.py [--relate-report PATH]

Without --relate-report the relate sample is rebuilt from the copy already
embedded in the viewer (a trimmed payload is kept as is and only re-signed).
The DEMO key is deliberately public demo material, never a production key.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from release_check.graph import ReleaseGraph  # noqa: E402
from release_check.receipt import load_or_create_key, sign_verdict_receipt  # noqa: E402
from release_check.verdict import EVIDENCE_REQUIREMENTS, HAZARD_SEVERITY, evaluate_release  # noqa: E402

VIEWER = ROOT / "viewer" / "index.html"
DEMO_KEY = ROOT / "demo" / "receipts" / "DEMO-private-key.pem"
SIGNED_BY = "release-check-DEMO"
SIGNED_AT = "2026-12-11T12:00:00+00:00"  # fixed so the build is reproducible

DEMO_RELEASES = {
    "failing": ROOT / "demo" / "failing_release.rl",
    "hold": ROOT / "demo" / "hold_release.rl",
    "clean": ROOT / "demo" / "clean_release.rl",
}

HAZARD_ORDER = tuple(HAZARD_SEVERITY)
REVIEW_KEEP = 40  # review candidates kept in the trimmed relate sample
MUST_KEEP = {"doc_path": "AGENTS.md", "superseded_decision_id": "ADR-0071", "line_number": 798}
HIT_KEYS = (
    "claim_id", "doc_path", "line_number", "line_text",
    "superseded_decision_id", "superseded_decision_title",
    "superseding_decision_id", "superseding_decision_title",
    "replaced_by", "direct_successor_titles", "classification", "hold", "disposition",
    "cited_sections", "replacement_sections", "path",
)
LABEL_TO_BLAST = {
    "Finding": "findings", "Artifact": "artifacts", "DocClaim": "doc_claims",
    "Decision": "decisions", "TestSuite": "test_suites",
}


def _fix_text(value: Any) -> Any:
    """Repair UTF-8 that was decoded as latin-1 or cp1252 somewhere upstream."""
    if isinstance(value, str):
        if "Â" in value or "Ã" in value:
            for enc in ("cp1252", "latin-1"):
                try:
                    return value.encode(enc).decode("utf-8")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    continue
        return value
    if isinstance(value, list):
        return [_fix_text(v) for v in value]
    if isinstance(value, dict):
        return {k: _fix_text(v) for k, v in value.items()}
    return value


def _scrub_urls(value: Any) -> Any:
    """The viewer makes no network references, so display text carries no URL scheme."""
    if isinstance(value, str):
        return re.sub(r"https?://", "", value, flags=re.I)
    if isinstance(value, list):
        return [_scrub_urls(v) for v in value]
    return value


def _display_hit(hit: dict[str, Any]) -> dict[str, Any]:
    out = {k: _scrub_urls(_fix_text(hit[k])) for k in HIT_KEYS if k in hit}
    if isinstance(out.get("line_text"), str):
        out["line_text"] = out["line_text"][:200]
    return out


def _is_must_keep(hit: dict[str, Any]) -> bool:
    return all(hit.get(k) == v for k, v in MUST_KEEP.items())


def derive_evidence(report: dict[str, Any]) -> None:
    """Fill evidence_states / not_checked using verdict.py's own rules.

    Only used for a saved report from before those fields existed; the inputs are
    the report's own blast_radius counts and per-check hit counts.
    """
    blast = report.get("blast_radius", {})
    states: dict[str, str] = {}
    not_checked: list[str] = []
    for name, (label, reason) in EVIDENCE_REQUIREMENTS.items():
        present = blast.get(LABEL_TO_BLAST[label], 0) > 0
        count = report["checks"][name]["count"]
        states[name] = ("FAIL" if count else "PASS") if present else "UNKNOWN"
        if not present:
            not_checked.append(name)
            report["checks"][name]["not_checked_reason"] = reason
            if name == "untested_risk_surface":
                report["checks"][name]["count_label"] = "high-risk files with no JUnit attached"
    report["evidence_states"] = states
    report["not_checked"] = not_checked


def mark_citation_only_docs_unchecked(report: dict[str, Any]) -> None:
    """The zero-config relate run has only citation DocClaims (no targets, no
    verification time), so the stale-doc rule had no evidence to read. Idempotent."""
    states = report.get("evidence_states") or {}
    stale = report["checks"]["stale_doc_claims"]
    if states.get("stale_doc_claims") != "PASS" or stale["count"] != 0:
        return
    states["stale_doc_claims"] = "UNKNOWN"
    stale["not_checked_reason"] = EVIDENCE_REQUIREMENTS["stale_doc_claims"][1]
    unchecked = set(report.get("not_checked", [])) | {"stale_doc_claims"}
    report["not_checked"] = [n for n in HAZARD_ORDER if n in unchecked]
    if "trimmed_view" in report:
        report["trimmed_view"]["evidence_states_derived"] = (
            "from blast_radius counts using release_check.verdict rules; stale_doc_claims marked "
            "not checked because every DocClaim here is a citation with no target files or verification time"
        )


def trim_relate(report: dict[str, Any], source_sha: str | None) -> dict[str, Any]:
    """Keep what the viewer displays; record exactly what was cut."""
    if "trimmed_view" in report:
        return report  # already trimmed: idempotent
    report = json.loads(json.dumps(report))
    sup = report["checks"]["superseded_references"]
    class_counts = dict(sorted(sup["class_counts"].items()))
    hold_hits = [_display_hit(h) for h in sup["hits"]]
    cands = sup["review_candidates"]
    kept = [c for c in cands[:REVIEW_KEEP]]
    kept_ids = {id(c) for c in kept}
    for c in cands:
        if _is_must_keep(c) and id(c) not in kept_ids:
            kept.append(c)
    if not any(_is_must_keep(c) for c in kept):
        raise RuntimeError("the AGENTS.md ADR-0071 citation (line 798) is missing from the relate report")
    review_kept = [_display_hit(c) for c in kept]
    sup["hits"] = hold_hits
    sup["review_candidates"] = review_kept
    sup["class_counts"] = class_counts
    report.setdefault("evidence_states", None)
    if not report["evidence_states"]:
        derive_evidence(report)
    report["trimmed_view"] = {
        "trimmed": True,
        "why": "The full relate report is about 1.1 MB; this view keeps what the viewer displays.",
        "source_report_sha256": source_sha,
        "full_counts": {
            "citations": sum(class_counts.values()),
            "likely_conflicts_hold": sup["count"],
            "review_candidates": sup["review_count"],
            "class_counts": class_counts,
        },
        "kept": {
            "hold_hits": len(hold_hits),
            "review_candidates": len(review_kept),
            "dropped_fields": ["context_chains", "other bulky per-hit context", "URL schemes in quoted text"],
        },
        "evidence_states_derived": "from blast_radius counts using release_check.verdict rules",
    }
    return report


def annotate_waivers(report: dict[str, Any], graph: ReleaseGraph) -> None:
    """Attach the graph's own WAIVES/SUPERSEDES facts to unwaived blocker hits."""
    superseders: dict[str, list[str]] = {}
    for e in graph.edges("SUPERSEDES"):
        superseders.setdefault(e.dst_id, []).append(e.src_id)
    waivers: dict[str, list[str]] = {}
    for e in graph.edges("WAIVES"):
        waivers.setdefault(e.dst_id, []).append(e.src_id)
    for hit in report["checks"]["unwaived_blockers"]["hits"]:
        waived_by = sorted(waivers.get(hit["finding_id"], []))
        if waived_by:
            hit["waiver_context"] = {
                "waived_by": waived_by,
                "superseded_by": {d: sorted(superseders.get(d, [])) for d in waived_by},
                "source": "graph WAIVES and SUPERSEDES edges, added by viewer/build_samples.py",
            }


def evaluate_demo(name: str) -> dict[str, Any]:
    db = DEMO_RELEASES[name]
    graph = ReleaseGraph.from_relate_db(db)
    report = evaluate_release(graph, read_only_db=db, backend="relate")
    annotate_waivers(report, graph)
    return report


EMBED_RE = re.compile(
    r'(<script id="embeddedSamples" type="application/json">\n)(.*?)(\n</script>)', re.S
)


def read_embedded(text: str) -> dict[str, Any]:
    m = EMBED_RE.search(text)
    if not m:
        raise RuntimeError("embeddedSamples block not found in viewer/index.html")
    return json.loads(m.group(2))


def render_block(samples: dict[str, Any]) -> str:
    lines = []
    for key in ("failing", "hold", "clean", "relate"):
        blob = json.dumps(samples[key], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        blob = blob.replace("</", "<\\/")  # never close the script tag
        lines.append(f'  "{key}": {blob}')
    return "{\n" + ",\n".join(lines) + "\n}"


def build(viewer: Path, relate_report: Path | None) -> dict[str, Any]:
    text = viewer.read_text(encoding="utf-8")
    key = load_or_create_key(DEMO_KEY)
    reports = {n: evaluate_demo(n) for n in DEMO_RELEASES}
    if relate_report is not None:
        raw = relate_report.read_bytes()
        source = json.loads(raw.decode("utf-8"))
        sha = "sha256:" + hashlib.sha256(raw).hexdigest()
    else:
        source = read_embedded(text)["relate"]["payload"]
        sha = None
    reports["relate"] = trim_relate(source, sha)
    mark_citation_only_docs_unchecked(reports["relate"])
    expect = {"failing": "NO_GO", "hold": "HOLD", "clean": "GO", "relate": "HOLD"}
    samples = {}
    for name, report in reports.items():
        if report["verdict"] != expect[name]:
            raise RuntimeError(f"{name}: expected {expect[name]}, got {report['verdict']}")
        samples[name] = sign_verdict_receipt(
            report, key=key, signed_by=SIGNED_BY, signed_at=SIGNED_AT
        )
    new_text = EMBED_RE.sub(lambda m: m.group(1) + render_block(samples) + m.group(3), text, count=1)
    if new_text != text:
        viewer.write_bytes(new_text.encode("utf-8"))
    return samples


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--viewer", type=Path, default=VIEWER, help="viewer HTML to rewrite in place")
    ap.add_argument("--relate-report", type=Path, default=None, help="saved relatedb/relate report.json")
    args = ap.parse_args(argv)
    samples = build(args.viewer, args.relate_report)
    for name, env in samples.items():
        print(f"{name}: {env['payload']['verdict']} signed {env['key_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
