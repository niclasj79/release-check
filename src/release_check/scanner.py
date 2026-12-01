"""Scan a repository/release fixture directory into a typed ReleaseGraph.

Reads ``release-manifest.json`` and computes live SHA-256 digests directly over
the files on disk (normalized to LF-safe raw bytes as stored on disk) so
artifact drift and stale doc claims reflect real file content, never mock flags.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from release_check.graph import ReleaseGraph


def _file_sha256(path: Path) -> str:
    data = path.read_bytes()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def scan_release_directory(repo_dir: str | Path) -> ReleaseGraph:
    """Scan ``repo_dir`` (containing ``release-manifest.json``) into a graph."""
    root = Path(repo_dir).resolve()
    manifest_path = root / "release-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"release-manifest.json not found in {root}; pass a valid release directory"
        )
    manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    release_id = str(manifest["release_id"])
    version = str(manifest.get("version", ""))
    graph = ReleaseGraph(release_id=release_id, version=version)

    graph.add_node(
        "Release",
        release_id,
        version=version,
        created_at=str(manifest.get("created_at", "")),
    )

    # Files and symbols — live SHA-256 hashed from actual files on disk
    for f_entry in manifest.get("files", []):
        rel_path = str(f_entry["path"]).replace("\\", "/")
        disk_path = root / rel_path
        if not disk_path.is_file():
            raise FileNotFoundError(f"manifest file missing on disk: {disk_path}")
        sha = _file_sha256(disk_path)
        graph.add_node(
            "File",
            rel_path,
            path=rel_path,
            risk_tier=str(f_entry.get("risk_tier", "low")).lower(),
            sha256=sha,
        )
        for sym in f_entry.get("symbols", []):
            sym_id = f"{rel_path}::{sym}"
            graph.add_node("Symbol", sym_id, name=str(sym), file_path=rel_path)
            graph.add_edge("DEFINES", "File", rel_path, "Symbol", sym_id)

    # Commits
    for c_entry in manifest.get("commits", []):
        cid = str(c_entry["id"])
        graph.add_node(
            "Commit",
            cid,
            message=str(c_entry.get("message", "")),
            author=str(c_entry.get("author", "")),
            committed_at=str(c_entry.get("committed_at", "")),
        )
        graph.add_edge("INCLUDES", "Release", release_id, "Commit", cid)
        for fpath in c_entry.get("files", []):
            norm = str(fpath).replace("\\", "/")
            if graph.get_node("File", norm) is None:
                disk_path = root / norm
                sha = _file_sha256(disk_path) if disk_path.is_file() else ""
                graph.add_node("File", norm, path=norm, risk_tier="low", sha256=sha)
            graph.add_edge("TOUCHES", "Commit", cid, "File", norm)

    # Decisions (nodes first, then SUPERSEDES/WAIVES edges)
    for d_entry in manifest.get("decisions", []):
        did = str(d_entry["id"])
        graph.add_node(
            "Decision",
            did,
            title=str(d_entry.get("title", "")),
            decided_at=str(d_entry.get("decided_at", "")),
        )

    # Findings
    for fn_entry in manifest.get("findings", []):
        fid = str(fn_entry["id"])
        target_file = str(fn_entry["target_file"]).replace("\\", "/")
        graph.add_node(
            "Finding",
            fid,
            severity=str(fn_entry.get("severity", "medium")).lower(),
            title=str(fn_entry.get("title", "")),
            target_file=target_file,
        )
        graph.add_edge("FLAGS", "Finding", fid, "File", target_file)
        target_sym = fn_entry.get("target_symbol")
        if target_sym:
            sym_id = f"{target_file}::{target_sym}"
            if graph.get_node("Symbol", sym_id) is not None:
                graph.add_edge("FLAGS", "Finding", fid, "Symbol", sym_id)

    for d_entry in manifest.get("decisions", []):
        did = str(d_entry["id"])
        for waived_id in d_entry.get("waives_findings", []):
            graph.add_edge("WAIVES", "Decision", did, "Finding", str(waived_id))
        for old_did in d_entry.get("supersedes", []):
            graph.add_edge("SUPERSEDES", "Decision", did, "Decision", str(old_did))

    # DocClaims
    for dc_entry in manifest.get("doc_claims", []):
        dc_id = str(dc_entry["id"])
        source_sha = str(dc_entry.get("source_sha", ""))
        if source_sha == "@live":
            # Convenience sentinel for clean fixtures: bind to first target's current SHA
            targets = dc_entry.get("targets", [])
            if targets:
                tnode = graph.get_node("File", str(targets[0]).replace("\\", "/"))
                source_sha = str(tnode.properties.get("sha256", "")) if tnode else ""
        graph.add_node(
            "DocClaim",
            dc_id,
            doc_path=str(dc_entry.get("doc_path", "")),
            claim_text=str(dc_entry.get("claim_text", "")),
            verified_at=str(dc_entry.get("verified_at", "")),
            source_sha=source_sha,
        )
        for target in dc_entry.get("targets", []):
            norm = str(target).replace("\\", "/")
            graph.add_edge("DOCUMENTS", "DocClaim", dc_id, "File", norm)
        for dec_ref in dc_entry.get("references_decisions", []):
            graph.add_edge("REFERENCES", "DocClaim", dc_id, "Decision", str(dec_ref))

    for dc_entry in manifest.get("doc_claims", []):
        sup_by = dc_entry.get("superseded_by")
        if sup_by:
            graph.add_edge("SUPERSEDES", "DocClaim", str(sup_by), "DocClaim", str(dc_entry["id"]))

    # TestSuites
    for ts_entry in manifest.get("test_suites", []):
        ts_id = str(ts_entry["id"])
        graph.add_node(
            "TestSuite",
            ts_id,
            name=str(ts_entry.get("name", ts_id)),
            status=str(ts_entry.get("status", "unknown")).lower(),
        )
        for covered in ts_entry.get("covers", []):
            norm = str(covered).replace("\\", "/")
            graph.add_edge("COVERS", "TestSuite", ts_id, "File", norm)

    # Artifacts
    for art_entry in manifest.get("artifacts", []):
        art_id = str(art_entry["id"])
        graph.add_node(
            "Artifact",
            art_id,
            name=str(art_entry.get("name", art_id)),
            built_at=str(art_entry.get("built_at", "")),
        )
        graph.add_edge("BUILDS", "Release", release_id, "Artifact", art_id)
        for dep in art_entry.get("derived_from", []):
            norm = str(dep["file"]).replace("\\", "/")
            recorded_sha = str(dep.get("input_sha256", ""))
            if recorded_sha == "@live":
                fnode = graph.get_node("File", norm)
                recorded_sha = str(fnode.properties.get("sha256", "")) if fnode else ""
            graph.add_edge(
                "DERIVES_FROM",
                "Artifact",
                art_id,
                "File",
                norm,
                input_sha256=recorded_sha,
            )

    return graph
