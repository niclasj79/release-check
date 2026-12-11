"""Graph entity causal explanation and release-to-release diffing.

Both operations work directly on persisted Relate ``.rl`` databases (read-only),
release fixture directories, Git repositories, or canonical graph snapshots,
with deterministic parity across Relate and memory backends.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from release_check.graph import Node, RelateGraphStore, ReleaseGraph, supersession_context
from release_check.verdict import HAZARD_SEVERITY, evaluate_release

EXPLAIN_SCHEMA = "release-check-explain/1"
DIFF_SCHEMA = "release-check-diff/1"


def _resolve_node(graph: ReleaseGraph, entity_ref: str) -> Node:
    """Resolve ``Label:id`` or bare ``id`` to a unique Node, failing loud if ambiguous."""
    if ":" in entity_ref:
        maybe_label, maybe_id = entity_ref.split(":", 1)
        exact = graph.get_node(maybe_label, maybe_id)
        if exact is not None:
            return exact

    matches = [n for n in graph.nodes() if n.node_id == entity_ref]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        opts = [f"{n.label}:{n.node_id}" for n in matches]
        raise ValueError(
            f"Ambiguous entity ID {entity_ref!r}; disambiguate with Label:id ({opts})"
        )
    sample = [f"{n.label}:{n.node_id}" for n in graph.nodes()[:12]]
    raise ValueError(
        f"Entity {entity_ref!r} not found in release graph {graph.release_id!r}; "
        f"sample entities: {sample}"
    )


def _neighborhood_from_relate(
    graph: ReleaseGraph,
    node: Node,
    *,
    read_only_db: str | Path | None,
    backend: str,
    replay: bool,
    queries_dir: Path | None,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    with RelateGraphStore(
        graph,
        read_only_db=read_only_db,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    ) as store:
        if store.backend == "relate-sdk" and store._relate_conn is not None:
            conn = store._relate_conn
            inc_rows = conn.execute(
                f"MATCH (src)-[r]->(n:{node.label} {{id: $nid}}) "
                "RETURN type(r) AS rel_type, labels(src) AS src_labels, src.id AS src_id, "
                "properties(r) AS props",
                {"nid": node.node_id},
            ).data()
            out_rows = conn.execute(
                f"MATCH (n:{node.label} {{id: $nid}})-[r]->(dst) "
                "RETURN type(r) AS rel_type, labels(dst) AS dst_labels, dst.id AS dst_id, "
                "properties(r) AS props",
                {"nid": node.node_id},
            ).data()
            incoming = sorted(
                [
                    {
                        "rel_type": str(r["rel_type"]),
                        "from_label": str((r.get("src_labels") or [""])[0]),
                        "from_id": str(r["src_id"]),
                        "properties": dict(sorted((r.get("props") or {}).items())),
                    }
                    for r in inc_rows
                ],
                key=lambda x: (x["rel_type"], x["from_label"], x["from_id"]),
            )
            outgoing = sorted(
                [
                    {
                        "rel_type": str(r["rel_type"]),
                        "to_label": str((r.get("dst_labels") or [""])[0]),
                        "to_id": str(r["dst_id"]),
                        "properties": dict(sorted((r.get("props") or {}).items())),
                    }
                    for r in out_rows
                ],
                key=lambda x: (x["rel_type"], x["to_label"], x["to_id"]),
            )
            return store.backend, incoming, outgoing

        incoming = [
            {
                "rel_type": e.rel_type,
                "from_label": e.src_label,
                "from_id": e.src_id,
                "properties": dict(sorted(e.properties.items())),
            }
            for e in graph.edges()
            if e.dst_label == node.label and e.dst_id == node.node_id
        ]
        incoming.sort(key=lambda x: (x["rel_type"], x["from_label"], x["from_id"]))
        outgoing = [
            {
                "rel_type": e.rel_type,
                "to_label": e.dst_label,
                "to_id": e.dst_id,
                "properties": dict(sorted(e.properties.items())),
            }
            for e in graph.edges()
            if e.src_label == node.label and e.src_id == node.node_id
        ]
        outgoing.sort(key=lambda x: (x["rel_type"], x["to_label"], x["to_id"]))
        return store.backend, incoming, outgoing


def _superseding_chain(graph: ReleaseGraph, dec_id: str, max_hops: int = 16) -> list[str]:
    """Return one lineage for waiver context, without inferring governing scope."""
    superseding_of: dict[str, list[str]] = {}
    for e in graph.edges("SUPERSEDES"):
        if e.src_label == "Decision" and e.dst_label == "Decision":
            superseding_of.setdefault(e.dst_id, []).append(e.src_id)
    trail = [dec_id]
    cur = dec_id
    for _ in range(max_hops):
        nexts = sorted(n for n in superseding_of.get(cur, []) if n not in trail)
        if not nexts:
            break
        cur = nexts[0]
        trail.append(cur)
    return trail if len(trail) > 1 else []


def _build_causal_notes(graph: ReleaseGraph, node: Node) -> list[str]:
    notes: list[str] = []
    rel_node = graph.get_node("Release", graph.release_id)
    rel_created_at = str(rel_node.properties.get("created_at", "")) if rel_node else ""

    def _expired_at(did: str) -> str | None:
        dnode = graph.get_node("Decision", did)
        if dnode is None:
            return None
        exp = str(dnode.properties.get("expires_at", ""))
        if exp and rel_created_at and exp < rel_created_at:
            return exp
        return None

    if node.label == "Finding":
        waivers = [
            e.src_id
            for e in graph.edges("WAIVES")
            if e.src_label == "Decision" and e.dst_label == "Finding" and e.dst_id == node.node_id
        ]
        if not waivers:
            notes.append(f"Finding {node.node_id} has never been waived by any Decision.")
        else:
            for did in sorted(waivers):
                chain = _superseding_chain(graph, did)
                exp = _expired_at(did)
                if chain:
                    notes.append(
                        f"Finding {node.node_id} was waived by Decision {did}, "
                        f"but {did} was superseded ({' -> '.join(chain)}), so the waiver is revoked."
                    )
                elif exp:
                    notes.append(
                        f"Finding {node.node_id} was waived by Decision {did}, "
                        f"but {did} expired at {exp} (before release created_at {rel_created_at}), "
                        f"so the waiver is inactive."
                    )
                else:
                    notes.append(
                        f"Finding {node.node_id} is actively waived by unsuperseded Decision {did}."
                    )
    elif node.label == "Decision":
        chain = _superseding_chain(graph, node.node_id)
        exp = _expired_at(node.node_id)
        if chain:
            direct = sorted(e.src_id for e in graph.edges("SUPERSEDES")
                            if e.src_label == e.dst_label == "Decision" and e.dst_id == node.node_id)
            notes.append(
                f"Decision {node.node_id} is marked superseded; replaced by (direct): {', '.join(direct)}. "
                "Replacement may be partial; review the cited clause."
            )
            for context in supersession_context(graph, node.node_id):
                notes.append(f"Supersession chain (context only): {' -> '.join(context)}.")
        elif exp:
            notes.append(
                f"Decision {node.node_id} is EXPIRED (expired at {exp}, before release created_at {rel_created_at})."
            )
        else:
            notes.append(f"Decision {node.node_id} is ACTIVE (not superseded).")
        cited_by = sorted(
            e.src_id
            for e in graph.edges("REFERENCES")
            if e.src_label == "DocClaim" and e.dst_label == "Decision" and e.dst_id == node.node_id
        )
        if cited_by:
            notes.append(f"Referenced by DocClaim(s): {', '.join(cited_by)}.")
    elif node.label == "File":
        file_sha = str(node.properties.get("sha256", ""))
        for e in graph.edges("DERIVES_FROM"):
            if e.dst_label == "File" and e.dst_id == node.node_id:
                rec = str(e.properties.get("input_sha256", ""))
                if rec != file_sha:
                    notes.append(
                        f"Artifact {e.src_id} drifted from {node.node_id}: "
                        f"recorded {rec[:19]}... != live {file_sha[:19]}..."
                    )
                else:
                    notes.append(f"Artifact {e.src_id} matches live SHA-256 of {node.node_id}.")
        suites = [
            (e.src_id, str((graph.get_node("TestSuite", e.src_id) or Node("TestSuite", e.src_id)).properties.get("status", "unknown")))
            for e in graph.edges("COVERS")
            if e.src_label == "TestSuite" and e.dst_label == "File" and e.dst_id == node.node_id
        ]
        if suites:
            summary = ", ".join(f"{sid} ({st})" for sid, st in sorted(suites))
            notes.append(f"Test coverage for {node.node_id}: {summary}.")
        elif str(node.properties.get("risk_tier", "low")).lower() == "high":
            notes.append(f"High-risk file {node.node_id} has no covering TestSuite.")
    elif node.label == "Artifact":
        for e in graph.edges("DERIVES_FROM"):
            if e.src_label == "Artifact" and e.src_id == node.node_id and e.dst_label == "File":
                fnode = graph.get_node("File", e.dst_id)
                cur_sha = str(fnode.properties.get("sha256", "")) if fnode else ""
                rec_sha = str(e.properties.get("input_sha256", ""))
                status = "MATCH" if rec_sha == cur_sha else "DRIFTED"
                notes.append(f"Input {e.dst_id}: {status} (recorded={rec_sha[:19]}..., live={cur_sha[:19]}...).")
    elif node.label == "DocClaim":
        sup = [
            e.src_id
            for e in graph.edges("SUPERSEDES")
            if e.src_label == "DocClaim" and e.dst_label == "DocClaim" and e.dst_id == node.node_id
        ]
        notes.append(
            f"DocClaim {node.node_id} is superseded by {', '.join(sorted(sup))}."
            if sup
            else f"DocClaim {node.node_id} is ACTIVE (not superseded)."
        )
        for hit in _doc_reference_evidence(graph, node.node_id):
            notes.append(
                f"{hit['doc_path']}:{hit['line_number'] or 'unknown'} cites {hit['superseded_decision_id']}; "
                f"replaced by (direct): {', '.join(hit['replaced_by'])}; "
                f"{hit['classification']} ({hit['disposition']})."
            )
    return notes


def _doc_reference_evidence(graph: ReleaseGraph, claim_id: str) -> list[dict[str, Any]]:
    with RelateGraphStore(graph, backend="memory") as store:
        return [h for h in store.run_query("superseded_references") if h["claim_id"] == claim_id]


def explain_entity(
    graph: ReleaseGraph,
    entity_ref: str,
    *,
    read_only_db: str | Path | None = None,
    backend: str = "auto",
    replay: bool = False,
    queries_dir: Path | None = None,
) -> dict[str, Any]:
    """Trace an entity's connected graph neighborhood, causal lineage, and hazard involvement."""
    node = _resolve_node(graph, entity_ref)
    backend_used, incoming, outgoing = _neighborhood_from_relate(
        graph,
        node,
        read_only_db=read_only_db,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    )
    report = evaluate_release(
        graph,
        read_only_db=read_only_db,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    )
    token = f"{node.label}:{node.node_id}"
    related_hits: dict[str, list[dict[str, Any]]] = {}
    for check_name, check_data in report["checks"].items():
        matched = [
            h
            for h in check_data["hits"]
            if token in (h.get("path") or []) or node.node_id in h.values()
        ]
        if matched:
            related_hits[check_name] = matched

    return {
        "schema": EXPLAIN_SCHEMA,
        "release_id": graph.release_id,
        "verdict": report["verdict"],
        "backend": backend_used,
        "node": node.canonical(),
        "incoming": incoming,
        "outgoing": outgoing,
        "causal_notes": _build_causal_notes(graph, node),
        "related_hits": related_hits,
    }


def _semantic_hit_key(check_name: str, hit: dict[str, Any]) -> tuple[str, ...]:
    """Release-ID-independent identity key so two releases can be meaningfully diffed."""
    if check_name == "unwaived_blockers":
        return (str(hit.get("finding_id", "")), str(hit.get("file_path", "")))
    if check_name == "artifact_provenance_drift":
        return (str(hit.get("file_path", "")),)
    if check_name == "stale_doc_claims":
        return (str(hit.get("claim_id", "")), str(hit.get("file_path", "")))
    if check_name == "superseded_references":
        return (
            str(hit.get("claim_id", "")),
            str(hit.get("superseded_decision_id", "")),
            str(hit.get("superseding_decision_id", "")),
            str(hit.get("line_number", "")),
            str(hit.get("line_text", "")),
            str(hit.get("classification", "")),
            str(hit.get("replaced_by", "")),
        )
    if check_name == "untested_risk_surface":
        return (str(hit.get("file_path", "")),)
    return (str(hit),)


def diff_releases(
    before_graph: ReleaseGraph,
    after_graph: ReleaseGraph,
    *,
    before_rl: str | Path | None = None,
    after_rl: str | Path | None = None,
    backend: str = "auto",
    replay: bool = False,
    queries_dir: Path | None = None,
) -> dict[str, Any]:
    """Compare two releases (e.g. RC1 vs GA) and classify resolved, new, and persisting hazards."""
    rep_before = evaluate_release(
        before_graph,
        read_only_db=before_rl,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    )
    rep_after = evaluate_release(
        after_graph,
        read_only_db=after_rl,
        backend=backend,
        replay=replay,
        queries_dir=queries_dir,
    )

    summary_delta = {
        k: rep_after["summary"][k] - rep_before["summary"][k]
        for k in HAZARD_SEVERITY
    }
    blast_keys = sorted(set(rep_before["blast_radius"]) | set(rep_after["blast_radius"]))
    blast_delta = {
        k: int(rep_after["blast_radius"].get(k, 0)) - int(rep_before["blast_radius"].get(k, 0))
        for k in blast_keys
    }

    resolved: dict[str, list[dict[str, Any]]] = {}
    introduced: dict[str, list[dict[str, Any]]] = {}
    persisting: dict[str, list[dict[str, Any]]] = {}
    for check_name in HAZARD_SEVERITY:
        b_map: dict[tuple[str, ...], dict[str, Any]] = {}
        for h in rep_before["checks"][check_name]["hits"]:
            b_map.setdefault(_semantic_hit_key(check_name, h), h)
        a_map: dict[tuple[str, ...], dict[str, Any]] = {}
        for h in rep_after["checks"][check_name]["hits"]:
            a_map.setdefault(_semantic_hit_key(check_name, h), h)

        res_list = [h for k, h in b_map.items() if k not in a_map]
        new_list = [h for k, h in a_map.items() if k not in b_map]
        per_list = [h for k, h in a_map.items() if k in b_map]
        if res_list:
            resolved[check_name] = res_list
        if new_list:
            introduced[check_name] = new_list
        if per_list:
            persisting[check_name] = per_list

    return {
        "schema": DIFF_SCHEMA,
        "before_release_id": rep_before["release_id"],
        "after_release_id": rep_after["release_id"],
        "backend": rep_after["backend"],
        "verdict_before": rep_before["verdict"],
        "verdict_after": rep_after["verdict"],
        "verdict_changed": rep_before["verdict"] != rep_after["verdict"],
        "summary_before": rep_before["summary"],
        "summary_after": rep_after["summary"],
        "summary_delta": summary_delta,
        "blast_radius_before": rep_before["blast_radius"],
        "blast_radius_after": rep_after["blast_radius"],
        "blast_radius_delta": blast_delta,
        "resolved": resolved,
        "introduced": introduced,
        "persisting": persisting,
    }
