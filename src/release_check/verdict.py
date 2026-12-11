"""Evaluate a ReleaseGraph through all six Cypher decision queries."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from release_check.graph import RelateGraphStore, ReleaseGraph, load_query_manifest

REPORT_SCHEMA = "release-check-report/1"

HAZARD_SEVERITY: dict[str, str] = {
    "unwaived_blockers": "NO_GO",
    "artifact_provenance_drift": "NO_GO",
    "stale_doc_claims": "HOLD",
    "superseded_references": "HOLD",
    "untested_risk_surface": "HOLD",
}


def evaluate_release(
    graph: ReleaseGraph,
    *,
    db_path: str | Path | None = None,
    read_only_db: str | Path | None = None,
    backend: str = "auto",
    replay: bool = False,
    queries_dir: Path | None = None,
) -> dict[str, Any]:
    """Run all six decision queries and return the schema-pinned report dict."""
    checks: dict[str, dict[str, Any]] = {}
    summary: dict[str, int] = {}
    has_no_go = False
    has_hold = False

    with RelateGraphStore(
        graph,
        db_path=db_path,
        read_only_db=read_only_db,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    ) as store:
        backend_used = store.backend
        for name, severity in HAZARD_SEVERITY.items():
            hits = store.run_query(name)
            review_candidates = []
            class_counts: dict[str, int] = {}
            if name == "superseded_references":
                for hit in hits:
                    cls = hit["classification"]
                    class_counts[cls] = class_counts.get(cls, 0) + 1
                review_candidates = [h for h in hits if not h["hold"]]
                hits = [h for h in hits if h["hold"]]
            count = len(hits)
            summary[name] = count
            checks[name] = {
                "severity": severity,
                "count": count,
                "hits": hits,
            }
            if name == "superseded_references":
                checks[name]["review_candidates"] = review_candidates
                checks[name]["review_count"] = len(review_candidates)
                checks[name]["class_counts"] = dict(sorted(class_counts.items()))
            if count > 0:
                if severity == "NO_GO":
                    has_no_go = True
                else:
                    has_hold = True

        blast_rows = store.run_query("blast_radius_summary")

    blast = (
        dict(blast_rows[0])
        if blast_rows
        else {
            "release_id": graph.release_id,
            "commits": 0,
            "files": 0,
            "symbols": 0,
            "doc_claims": 0,
            "test_suites": 0,
            "findings": 0,
            "decisions": 0,
            "artifacts": 0,
        }
    )
    blast.pop("release_id", None)

    verdict = "NO_GO" if has_no_go else ("HOLD" if has_hold else "GO")

    return {
        "schema": REPORT_SCHEMA,
        "release_id": graph.release_id,
        "version": graph.version,
        "backend": backend_used,
        "replay": bool(replay),
        "verdict": verdict,
        "graph_digest": graph.graph_digest(),
        "summary": summary,
        "blast_radius": blast,
        "checks": checks,
        "cypher_queries": load_query_manifest(queries_dir),
    }


def evaluate_relate_database(
    db_path: str | Path,
    *,
    release_id: str | None = None,
    replay: bool = False,
    queries_dir: Path | None = None,
) -> dict[str, Any]:
    """Evaluate an existing persisted Relate ``.rl`` file read-only without re-seeding."""
    graph = ReleaseGraph.from_relate_db(db_path, release_id=release_id)
    return evaluate_release(
        graph,
        read_only_db=None if replay else db_path,
        backend="memory" if replay else "relate",
        replay=replay,
        queries_dir=queries_dir,
    )
