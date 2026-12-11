"""Evaluate a ReleaseGraph through all six Cypher decision queries."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from release_check.graph import RelateGraphStore, ReleaseGraph, load_query_manifest

REPORT_SCHEMA = "release-check-report/1"

HAZARD_SEVERITY: dict[str, str] = {
    "unwaived_blockers": "NO_GO",
    "artifact_provenance_drift": "NO_GO",
    "stale_doc_claims": "HOLD",
    "superseded_references": "HOLD",
    "untested_risk_surface": "HOLD",
}

# A rule cannot pass solely because its input evidence was never attached.
EVIDENCE_REQUIREMENTS: dict[str, tuple[str, str]] = {
    "unwaived_blockers": ("Finding", "no Finding nodes or SARIF supplied"),
    "artifact_provenance_drift": (
        "Artifact", "no Artifact with a recorded input digest (DERIVES_FROM input_sha256)"
    ),
    "stale_doc_claims": (
        "DocClaim", "no DocClaim with documented target files and a verification time"
    ),
    "superseded_references": ("Decision", "no Decision nodes"),
    "untested_risk_surface": (
        "TestSuite", "no TestSuite nodes with COVERS edges (no JUnit attached)"
    ),
}


def release_finding_paths(graph: ReleaseGraph) -> list[tuple[str, str, str]]:
    """(finding, commit, file) triples on the path unwaived_blockers.cypher reads."""
    rid = graph.release_id
    commits = {e.dst_id for e in graph.edges("INCLUDES") if e.src_id == rid and e.dst_label == "Commit"}
    touched: dict[str, list[str]] = {}
    for e in graph.edges("TOUCHES"):
        if e.src_id in commits and e.dst_label == "File":
            touched.setdefault(e.dst_id, []).append(e.src_id)
    out = []
    for e in graph.edges("FLAGS"):
        if e.src_label == "Finding" and e.dst_label == "File" and e.dst_id in touched:
            for c in touched[e.dst_id]:
                out.append((e.src_id, c, e.dst_id))
    return sorted(out)


def release_artifact_witnesses(graph: ReleaseGraph) -> list[tuple[str, str]]:
    """(artifact, file) pairs: Release-[:BUILDS]->Artifact-[:DERIVES_FROM {input_sha256}]->File."""
    rid = graph.release_id
    built = {e.dst_id for e in graph.edges("BUILDS") if e.src_id == rid and e.src_label == "Release"}
    return sorted(
        (e.src_id, e.dst_id)
        for e in graph.edges("DERIVES_FROM")
        if e.src_id in built
        and e.dst_label == "File"
        and str(e.properties.get("input_sha256", ""))
        and graph.get_node("File", e.dst_id) is not None
    )


def _evidence_present(graph: ReleaseGraph, name: str, sarif_supplied: bool) -> bool:
    """True only when the evidence the rule's query actually reads exists.

    A bare node is not enough: a citation-only DocClaim has no targets and no
    verification time, a Finding off the release path is never read, and an
    Artifact not built by the Release is never read.
    """
    if name == "unwaived_blockers":
        return sarif_supplied or bool(release_finding_paths(graph))
    if name == "artifact_provenance_drift":
        return bool(release_artifact_witnesses(graph))
    if name == "stale_doc_claims":
        documented = {e.src_id for e in graph.edges("DOCUMENTS")}
        return any(
            n.node_id in documented and str(n.properties.get("verified_at", ""))
            for n in graph.nodes("DocClaim")
        )
    if name == "superseded_references":
        return bool(graph.nodes("Decision"))
    if name == "untested_risk_surface":
        return bool(graph.edges("COVERS")) and bool(graph.nodes("TestSuite"))
    return bool(graph.nodes(EVIDENCE_REQUIREMENTS[name][0]))


def evaluate_release(
    graph: ReleaseGraph,
    *,
    db_path: str | Path | None = None,
    read_only_db: str | Path | None = None,
    backend: str = "auto",
    replay: bool = False,
    queries_dir: Path | None = None,
    policy: Mapping[str, Any] | None = None,
    sarif_supplied: bool = False,
) -> dict[str, Any]:
    """Run the queries, distinguishing missing evidence from satisfied rules.

    Callers can pass the already-loaded policy overlay and whether SARIF was
    supplied (including a valid report containing no findings). These values
    may also be persisted as ``strict_evidence`` and ``sarif_supplied`` on the
    release node so snapshot/database evaluation preserves their meaning.
    """
    release = graph.get_node("Release", graph.release_id)
    release_properties = release.properties if release else {}
    strict_evidence = (policy or {}).get(
        "strict_evidence", release_properties.get("strict_evidence", False)
    ) is True
    sarif_supplied = sarif_supplied or release_properties.get("sarif_supplied") is True

    with RelateGraphStore(
        graph,
        db_path=db_path,
        read_only_db=read_only_db,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    ) as store:
        return evaluate_with_store(
            graph,
            store,
            backend_used=store.backend,
            replay=replay,
            queries_dir=queries_dir,
            strict_evidence=strict_evidence,
            sarif_supplied=sarif_supplied,
        )


def evaluate_with_store(
    graph: ReleaseGraph,
    store: RelateGraphStore,
    *,
    backend_used: str,
    replay: bool,
    queries_dir: Path | None,
    strict_evidence: bool,
    sarif_supplied: bool,
) -> dict[str, Any]:
    """Apply the verdict logic to an open query store (shared with the what-if simulator)."""
    checks: dict[str, dict[str, Any]] = {}
    summary: dict[str, int] = {}
    evidence_states: dict[str, str] = {}
    not_checked: list[str] = []
    has_no_go = False
    has_hold = False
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
        _, missing_reason = EVIDENCE_REQUIREMENTS[name]
        present = _evidence_present(graph, name, sarif_supplied)
        # UNKNOWN = could not verify. A query hit still raises its original severity.
        state = ("FAIL" if count else "PASS") if present else "UNKNOWN"
        evidence_states[name] = state
        summary[name] = count
        checks[name] = {
            "severity": severity,
            "count": count,
            "hits": hits,
        }
        if state == "UNKNOWN":
            not_checked.append(name)
            checks[name]["not_checked_reason"] = missing_reason
            if name == "untested_risk_surface":
                checks[name]["count_label"] = "high-risk files with no JUnit attached"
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

    has_hold = has_hold or (strict_evidence and bool(not_checked))
    verdict = "NO_GO" if has_no_go else ("HOLD" if has_hold else "GO")
    suites = graph.nodes("TestSuite")
    test_suite_status = {
        "total": len(suites),
        "passed": sum(1 for n in suites if n.properties.get("status") == "passed"),
    }

    return {
        "schema": REPORT_SCHEMA,
        "release_id": graph.release_id,
        "version": graph.version,
        "backend": backend_used,
        "replay": bool(replay),
        "verdict": verdict,
        "graph_digest": graph.graph_digest(),
        "strict_evidence": strict_evidence,
        "evidence_states": evidence_states,
        "not_checked": not_checked,
        "summary": summary,
        "blast_radius": blast,
        "test_suite_status": test_suite_status,
        "checks": checks,
        "cypher_queries": load_query_manifest(queries_dir),
    }


def evaluate_relate_database(
    db_path: str | Path,
    *,
    release_id: str | None = None,
    replay: bool = False,
    queries_dir: Path | None = None,
    policy: Mapping[str, Any] | None = None,
    sarif_supplied: bool = False,
) -> dict[str, Any]:
    """Evaluate an existing persisted Relate ``.rl`` file read-only without re-seeding."""
    graph = ReleaseGraph.from_relate_db(db_path, release_id=release_id)
    return evaluate_release(
        graph,
        read_only_db=None if replay else db_path,
        backend="memory" if replay else "relate",
        replay=replay,
        queries_dir=queries_dir,
        policy=policy,
        sarif_supplied=sarif_supplied,
    )
