"""Counterfactual what-if simulation over a Release Check graph.

Applies hypothetical release-governance mutations (revoking a decision waiver,
waiving a finding, marking a test suite green, or rebuilding a drifted artifact)
using real Cypher 25 transactions inside an isolated in-memory Relate session
(with rollback) — never mutating any persisted ``.rl`` file on disk — and diffs
baseline vs. simulated verdicts and multi-hop evidence hits.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from release_check.graph import RelateGraphStore, ReleaseGraph, load_query_manifest
from release_check.verdict import HAZARD_SEVERITY, REPORT_SCHEMA, evaluate_release

WHAT_IF_SCHEMA = "release-check-what-if/1"


def _canonical_hit_key(hit: dict[str, Any]) -> str:
    return json.dumps(hit, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _validate_mutation_targets(
    graph: ReleaseGraph,
    *,
    revoke_decisions: Sequence[str],
    waive_findings: Sequence[str],
    pass_suites: Sequence[str],
    rebuild_artifacts: Sequence[str],
) -> None:
    if not (revoke_decisions or waive_findings or pass_suites or rebuild_artifacts):
        raise ValueError(
            "what-if requires at least one mutation: "
            "--revoke-decision, --waive, --pass-suite, or --rebuild-artifact"
        )
    for did in revoke_decisions:
        if graph.get_node("Decision", did) is None:
            avail = [n.node_id for n in graph.nodes("Decision")]
            raise ValueError(f"Decision {did!r} not found in graph; available: {avail}")
    for fid in waive_findings:
        if graph.get_node("Finding", fid) is None:
            avail = [n.node_id for n in graph.nodes("Finding")]
            raise ValueError(f"Finding {fid!r} not found in graph; available: {avail}")
    for tsid in pass_suites:
        if graph.get_node("TestSuite", tsid) is None:
            avail = [n.node_id for n in graph.nodes("TestSuite")]
            raise ValueError(f"TestSuite {tsid!r} not found in graph; available: {avail}")
    for aid in rebuild_artifacts:
        if graph.get_node("Artifact", aid) is None:
            avail = [n.node_id for n in graph.nodes("Artifact")]
            raise ValueError(f"Artifact {aid!r} not found in graph; available: {avail}")


def _build_mutated_graph(
    graph: ReleaseGraph,
    *,
    revoke_decisions: Sequence[str],
    waive_findings: Sequence[str],
    pass_suites: Sequence[str],
    rebuild_artifacts: Sequence[str],
) -> ReleaseGraph:
    """Return a cloned ReleaseGraph with hypothetical mutations applied."""
    data = graph.to_dict()
    pass_set = set(pass_suites)
    rebuild_set = set(rebuild_artifacts)
    file_shas = {
        n["id"]: str((n.get("properties") or {}).get("sha256", ""))
        for n in data["nodes"]
        if n["label"] == "File"
    }

    for node in data["nodes"]:
        if node["label"] == "TestSuite" and node["id"] in pass_set:
            node["properties"]["status"] = "passed"
    for edge in data["edges"]:
        if (
            edge["type"] == "DERIVES_FROM"
            and edge["src_label"] == "Artifact"
            and edge["src_id"] in rebuild_set
            and edge["dst_label"] == "File"
        ):
            edge["properties"]["input_sha256"] = file_shas.get(edge["dst_id"], "")

    mutated = ReleaseGraph.from_dict(data)
    for did in revoke_decisions:
        rev_id = f"WHATIF-REVOKE-{did}"
        mutated.add_node(
            "Decision",
            rev_id,
            title=f"[What-If] Revoke decision {did}",
            decided_at="2099-01-01T00:00:00Z",
        )
        mutated.add_edge("SUPERSEDES", "Decision", rev_id, "Decision", did)
    for fid in waive_findings:
        waive_id = f"WHATIF-WAIVE-{fid}"
        mutated.add_node(
            "Decision",
            waive_id,
            title=f"[What-If] Waive finding {fid}",
            decided_at="2099-01-01T00:00:00Z",
        )
        mutated.add_edge("WAIVES", "Decision", waive_id, "Finding", fid)
    return mutated


def _simulate_in_relate_transaction(
    graph: ReleaseGraph,
    mutated_digest: str,
    *,
    revoke_decisions: Sequence[str],
    waive_findings: Sequence[str],
    pass_suites: Sequence[str],
    rebuild_artifacts: Sequence[str],
    queries_dir: Path | None = None,
) -> dict[str, Any]:
    """Run Cypher mutations inside a single Relate transaction, evaluate, and rollback."""
    with RelateGraphStore(graph, backend="relate", queries_dir=queries_dir) as store:
        conn = store._relate_conn
        prev_ac = getattr(conn, "autocommit", True)
        try:
            if hasattr(conn, "autocommit"):
                conn.autocommit = False

            for did in revoke_decisions:
                rev_id = f"WHATIF-REVOKE-{did}"
                cur = conn.execute(
                    "MATCH (old:Decision {id: $did}) "
                    "CREATE (rev:Decision {id: $rev_id, title: $title, decided_at: '2099-01-01T00:00:00Z'}) "
                    "CREATE (rev)-[:SUPERSEDES]->(old)",
                    {"did": did, "rev_id": rev_id, "title": f"[What-If] Revoke decision {did}"},
                )
                if hasattr(cur, "close"):
                    cur.close()

            for fid in waive_findings:
                waive_id = f"WHATIF-WAIVE-{fid}"
                cur = conn.execute(
                    "MATCH (f:Finding {id: $fid}) "
                    "CREATE (w:Decision {id: $waive_id, title: $title, decided_at: '2099-01-01T00:00:00Z'}) "
                    "CREATE (w)-[:WAIVES]->(f)",
                    {"fid": fid, "waive_id": waive_id, "title": f"[What-If] Waive finding {fid}"},
                )
                if hasattr(cur, "close"):
                    cur.close()

            for tsid in pass_suites:
                cur = conn.execute(
                    "MATCH (t:TestSuite {id: $tsid}) SET t.status = 'passed'",
                    {"tsid": tsid},
                )
                if hasattr(cur, "close"):
                    cur.close()

            for aid in rebuild_artifacts:
                cur = conn.execute(
                    "MATCH (a:Artifact {id: $aid})-[dep:DERIVES_FROM]->(f:File) "
                    "SET dep.input_sha256 = f.sha256",
                    {"aid": aid},
                )
                if hasattr(cur, "close"):
                    cur.close()

            checks: dict[str, dict[str, Any]] = {}
            summary: dict[str, int] = {}
            has_no_go = False
            has_hold = False
            for name, severity in HAZARD_SEVERITY.items():
                hits = store.run_query(name)
                count = len(hits)
                summary[name] = count
                checks[name] = {"severity": severity, "count": count, "hits": hits}
                if count > 0:
                    if severity == "NO_GO":
                        has_no_go = True
                    else:
                        has_hold = True
            blast_rows = store.run_query("blast_radius_summary")
        finally:
            if hasattr(conn, "rollback"):
                conn.rollback()
            if hasattr(conn, "autocommit"):
                conn.autocommit = prev_ac

    blast = dict(blast_rows[0]) if blast_rows else {}
    blast.pop("release_id", None)
    verdict = "NO_GO" if has_no_go else ("HOLD" if has_hold else "GO")
    return {
        "schema": REPORT_SCHEMA,
        "release_id": graph.release_id,
        "version": graph.version,
        "backend": "relate-sdk",
        "replay": False,
        "verdict": verdict,
        "graph_digest": mutated_digest,
        "summary": summary,
        "blast_radius": blast,
        "checks": checks,
        "cypher_queries": load_query_manifest(queries_dir),
    }


def simulate_what_if(
    graph: ReleaseGraph,
    *,
    read_only_db: str | Path | None = None,
    backend: str = "auto",
    replay: bool = False,
    revoke_decisions: Sequence[str] = (),
    waive_findings: Sequence[str] = (),
    pass_suites: Sequence[str] = (),
    rebuild_artifacts: Sequence[str] = (),
    queries_dir: Path | None = None,
) -> dict[str, Any]:
    """Run a counterfactual simulation and return a structured before/after diff."""
    revokes = list(dict.fromkeys(revoke_decisions))
    waives = list(dict.fromkeys(waive_findings))
    passes = list(dict.fromkeys(pass_suites))
    rebuilds = list(dict.fromkeys(rebuild_artifacts))

    _validate_mutation_targets(
        graph,
        revoke_decisions=revokes,
        waive_findings=waives,
        pass_suites=passes,
        rebuild_artifacts=rebuilds,
    )

    baseline = evaluate_release(
        graph,
        read_only_db=read_only_db,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    )
    mutated_graph = _build_mutated_graph(
        graph,
        revoke_decisions=revokes,
        waive_findings=waives,
        pass_suites=passes,
        rebuild_artifacts=rebuilds,
    )

    if baseline["backend"] == "relate-sdk":
        simulated = _simulate_in_relate_transaction(
            graph,
            mutated_graph.graph_digest(),
            revoke_decisions=revokes,
            waive_findings=waives,
            pass_suites=passes,
            rebuild_artifacts=rebuilds,
            queries_dir=queries_dir,
        )
    else:
        simulated = evaluate_release(
            mutated_graph,
            backend="memory",
            replay=replay,
            queries_dir=queries_dir,
        )

    summary_delta = {
        k: simulated["summary"][k] - baseline["summary"][k]
        for k in HAZARD_SEVERITY
    }
    resolved_hits: dict[str, list[dict[str, Any]]] = {}
    introduced_hits: dict[str, list[dict[str, Any]]] = {}
    for name in HAZARD_SEVERITY:
        before_map = {_canonical_hit_key(h): h for h in baseline["checks"][name]["hits"]}
        after_map = {_canonical_hit_key(h): h for h in simulated["checks"][name]["hits"]}
        res = [h for k, h in before_map.items() if k not in after_map]
        intro = [h for k, h in after_map.items() if k not in before_map]
        if res:
            resolved_hits[name] = res
        if intro:
            introduced_hits[name] = intro

    mutations = (
        [{"op": "revoke_decision", "target": d} for d in revokes]
        + [{"op": "waive_finding", "target": f} for f in waives]
        + [{"op": "pass_suite", "target": s} for s in passes]
        + [{"op": "rebuild_artifact", "target": a} for a in rebuilds]
    )

    return {
        "schema": WHAT_IF_SCHEMA,
        "release_id": graph.release_id,
        "backend": simulated["backend"],
        "replay": bool(replay),
        "mutations": mutations,
        "verdict_before": baseline["verdict"],
        "verdict_after": simulated["verdict"],
        "verdict_changed": baseline["verdict"] != simulated["verdict"],
        "summary_before": baseline["summary"],
        "summary_after": simulated["summary"],
        "summary_delta": summary_delta,
        "resolved_hits": resolved_hits,
        "introduced_hits": introduced_hits,
        "baseline": baseline,
        "simulated": simulated,
    }
