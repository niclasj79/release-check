"""Scan a release fixture directory or real Git repository into a typed ReleaseGraph.

Reads ``release-manifest.json`` (or real ``git log`` history plus an optional
``release-policy.json`` overlay) and computes live SHA-256 digests directly over
the files on disk so artifact drift and stale doc claims reflect real file
content, never mock flags.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from release_check.graph import ReleaseGraph
from release_check.importers import (
    discover_markdown_adrs_and_docs,
    load_junit_test_suites,
    load_sarif_findings,
)


_RUST_SYMBOL_RE = re.compile(
    r"^\s*pub(?:\([^)]*\))?\s+(?:async\s+)?(?:unsafe\s+)?(?:const\s+)?"
    r"(?:fn|struct|enum|trait|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b",
    re.MULTILINE,
)

_TS_JS_SYMBOL_RE = re.compile(
    r"^\s*export\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?"
    r"(?:function\*?|class|interface|type|enum|const)\s+([A-Za-z_$][A-Za-z0-9_$]*)\b",
    re.MULTILINE,
)


def _file_sha256(path: Path) -> str:
    data = path.read_bytes()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _to_utc_iso(ts: str) -> str:
    """Normalize an ISO-8601 timestamp string to UTC ``YYYY-MM-DDTHH:MM:SSZ``."""
    raw = ts.strip()
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return raw


def _extract_source_symbols(path: Path) -> list[str]:
    """Extract top-level public symbols from Python (.py), Rust (.rs), or TS/JS files."""
    suffix = path.suffix.lower()
    if suffix == ".py":
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError):
            return []
        names: list[str] = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not node.name.startswith("_"):
                    names.append(node.name)
        return names

    if suffix == ".rs":
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return []
        return list(dict.fromkeys(_RUST_SYMBOL_RE.findall(text)))

    if suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return []
        return list(dict.fromkeys(_TS_JS_SYMBOL_RE.findall(text)))

    return []


_LOW_RISK_EXTENSIONS: tuple[str, ...] = (
    ".md",
    ".rst",
    ".txt",
    ".json",
    ".toml",
    ".yml",
    ".yaml",
    ".csv",
    ".lock",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".pdf",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".mp4",
    ".webm",
    ".mp3",
    ".wav",
)


def _infer_risk_tier(rel_path: str) -> str:
    norm = rel_path.lower()
    if norm.startswith(("docs/", "fixture_repo/", "fixtures/", "testdata/", "examples/")) or norm.endswith(
        _LOW_RISK_EXTENSIONS
    ):
        return "low"
    if norm.startswith(("queries/", "tests/")) or "/tests/" in norm:
        return "medium"
    if (
        norm.startswith("src/")
        or "/src/" in norm
        or any(token in norm for token in ("auth", "crypto", "security", "payment", "receipt"))
    ):
        return "high"
    return "low"


def _apply_overlay_entities(
    graph: ReleaseGraph,
    release_id: str,
    overlay: dict[str, Any],
) -> None:
    """Populate decisions, findings, doc claims, test suites, and artifacts."""
    # Decisions (nodes first, then SUPERSEDES/WAIVES edges)
    for d_entry in overlay.get("decisions", []):
        did = str(d_entry["id"])
        dec_props: dict[str, Any] = {
            "title": str(d_entry.get("title", "")),
            "decided_at": _to_utc_iso(str(d_entry.get("decided_at", ""))),
        }
        dec_props["section_references"] = list(d_entry.get("section_references") or [])
        raw_exp = d_entry.get("expires_at") or d_entry.get("valid_until")
        if raw_exp:
            dec_props["expires_at"] = _to_utc_iso(str(raw_exp))
        graph.add_node("Decision", did, **dec_props)

    # Findings
    for fn_entry in overlay.get("findings", []):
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

    for d_entry in overlay.get("decisions", []):
        did = str(d_entry["id"])
        for waived_id in d_entry.get("waives_findings", []):
            graph.add_edge("WAIVES", "Decision", did, "Finding", str(waived_id))
        for old_did in d_entry.get("supersedes", []):
            graph.add_edge("SUPERSEDES", "Decision", did, "Decision", str(old_did))

    # DocClaims (resolve per-target source_sha onto each DOCUMENTS edge)
    for dc_entry in overlay.get("doc_claims", []):
        dc_id = str(dc_entry["id"])
        raw_source_sha = str(dc_entry.get("source_sha", ""))
        raw_targets = dc_entry.get("targets", [])
        target_shas_map: dict[str, str] = {
            str(k).replace("\\", "/"): str(v)
            for k, v in (dc_entry.get("target_shas") or {}).items()
        }

        normalized_targets: list[tuple[str, str]] = []
        for entry in raw_targets:
            if isinstance(entry, dict):
                norm = str(entry["file"]).replace("\\", "/")
                t_sha = str(entry.get("source_sha", raw_source_sha))
            else:
                norm = str(entry).replace("\\", "/")
                t_sha = target_shas_map.get(norm, raw_source_sha)
            if t_sha == "@live":
                tnode = graph.get_node("File", norm)
                t_sha = str(tnode.properties.get("sha256", "")) if tnode else ""
            elif (
                raw_source_sha
                and raw_source_sha != "@live"
                and norm not in target_shas_map
                and not isinstance(entry, dict)
                and len(raw_targets) > 1
            ):
                # A single claim-level SHA cannot match multiple distinct files.
                t_sha = ""
            normalized_targets.append((norm, t_sha))

        node_source_sha = (
            normalized_targets[0][1]
            if len(normalized_targets) == 1
            else ("" if raw_source_sha == "@live" else raw_source_sha)
        )
        graph.add_node(
            "DocClaim",
            dc_id,
            doc_path=str(dc_entry.get("doc_path", "")),
            claim_text=str(dc_entry.get("claim_text", "")),
            verified_at=_to_utc_iso(str(dc_entry.get("verified_at", ""))),
            source_sha=node_source_sha,
            **{key: dc_entry[key] for key in (
                "line_number", "line_text", "historical", "section_references"
            ) if key in dc_entry},
        )
        for norm, edge_sha in normalized_targets:
            graph.add_edge("DOCUMENTS", "DocClaim", dc_id, "File", norm, source_sha=edge_sha)
        for dec_ref in dc_entry.get("references_decisions", []):
            graph.add_edge("REFERENCES", "DocClaim", dc_id, "Decision", str(dec_ref))

    for dc_entry in overlay.get("doc_claims", []):
        sup_by = dc_entry.get("superseded_by")
        if sup_by:
            graph.add_edge("SUPERSEDES", "DocClaim", str(sup_by), "DocClaim", str(dc_entry["id"]))

    # TestSuites
    for ts_entry in overlay.get("test_suites", []):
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
    for art_entry in overlay.get("artifacts", []):
        art_id = str(art_entry["id"])
        graph.add_node(
            "Artifact",
            art_id,
            name=str(art_entry.get("name", art_id)),
            built_at=_to_utc_iso(str(art_entry.get("built_at", ""))),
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


def scan_git_repository(
    repo_dir: str | Path,
    *,
    since: str | None = None,
    max_commits: int = 15,
    release_id: str | None = None,
    version: str | None = None,
    policy_path: str | Path | None = None,
    auto_adrs: bool = True,
    adr_dirs: Sequence[str | Path] = (),
    sarif_paths: Sequence[str | Path] = (),
    junit_specs: Sequence[str | Path] = (),
) -> ReleaseGraph:
    """Scan a real Git repository into a ReleaseGraph.

    Reads commits and touched files directly from ``git log``, hashes every
    existing touched file on disk with live SHA-256, extracts public symbols
    from Python (AST), Rust, and TypeScript/JavaScript sources, auto-discovers
    Markdown ADRs (when ``auto_adrs=True`` or ``adr_dirs`` is given), imports
    optional SARIF 2.1.0 security scans and JUnit XML test suites, and merges
    any optional ``policy_path`` (or ``<repo_dir>/release-policy.json``).
    """
    root = Path(repo_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"git repository directory not found: {root}")
    if max_commits < 1:
        raise ValueError(f"max_commits must be >= 1, got {max_commits}")

    head_proc = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if head_proc.returncode != 0:
        raise RuntimeError(
            f"{root} is not a valid git repository with a HEAD commit: "
            f"{head_proc.stderr.strip()}"
        )
    head_short = head_proc.stdout.strip()

    overlay: dict[str, Any] = {}
    if policy_path is not None:
        ppath = Path(policy_path).resolve()
        if not ppath.is_file():
            raise FileNotFoundError(f"policy overlay file not found: {ppath}")
        overlay = json.loads(ppath.read_text(encoding="utf-8"))
    else:
        default_policy = root / "release-policy.json"
        if default_policy.is_file():
            overlay = json.loads(default_policy.read_text(encoding="utf-8"))

    rev_range = f"{since}..HEAD" if since else "HEAD"
    log_cmd = [
        "git",
        "-C",
        str(root),
        "log",
        rev_range,
        "--no-merges",
        "--name-only",
        "--pretty=format:COMMIT\x1f%h\x1f%cI\x1f%an\x1f%s",
    ]
    if not since:
        log_cmd.insert(4, f"-n{max_commits}")

    log_proc = subprocess.run(
        log_cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if log_proc.returncode != 0:
        raise RuntimeError(f"git log failed in {root}: {log_proc.stderr.strip()}")

    commits: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in log_proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("COMMIT\x1f"):
            parts = line.split("\x1f", 4)
            if len(parts) < 5:
                continue
            current = {
                "id": parts[1],
                "committed_at": _to_utc_iso(parts[2]),
                "author": parts[3],
                "message": parts[4],
                "files": [],
            }
            commits.append(current)
        elif current is not None:
            norm = line.replace("\\", "/")
            if norm not in current["files"]:
                current["files"].append(norm)

    if not commits:
        raise ValueError(
            f"git log produced 0 commits for {root} (range={rev_range!r}); "
            "nothing to evaluate"
        )

    rel_id = str(release_id or overlay.get("release_id") or f"git-{head_short}")
    ver = str(version or overlay.get("version") or head_short)
    created_at = _to_utc_iso(str(overlay.get("created_at") or commits[0]["committed_at"]))

    graph = ReleaseGraph(release_id=rel_id, version=ver)
    # Persist how the evidence was gathered so an exported .rl or snapshot
    # re-checked later keeps the same meaning (set only when true).
    release_flags: dict[str, Any] = {}
    if overlay.get("strict_evidence") is True:
        release_flags["strict_evidence"] = True
    if sarif_paths:
        release_flags["sarif_supplied"] = True
    graph.add_node("Release", rel_id, version=ver, created_at=created_at, **release_flags)

    # Optional explicit file risk/symbol overrides from policy overlay
    file_overrides: dict[str, dict[str, Any]] = {
        str(f["path"]).replace("\\", "/"): f for f in overlay.get("files", [])
    }

    def _ensure_file_node(norm_path: str) -> None:
        if graph.get_node("File", norm_path) is not None:
            return
        disk_path = root / norm_path
        override = file_overrides.get(norm_path, {})
        risk = str(override.get("risk_tier") or _infer_risk_tier(norm_path)).lower()
        sha = _file_sha256(disk_path) if disk_path.is_file() else ""
        graph.add_node("File", norm_path, path=norm_path, risk_tier=risk, sha256=sha)
        symbols = override.get("symbols")
        if symbols is None and disk_path.is_file():
            symbols = _extract_source_symbols(disk_path)
        for sym in symbols or []:
            sym_id = f"{norm_path}::{sym}"
            graph.add_node("Symbol", sym_id, name=str(sym), file_path=norm_path)
            graph.add_edge("DEFINES", "File", norm_path, "Symbol", sym_id)

    for norm_path in sorted(file_overrides):
        _ensure_file_node(norm_path)

    for c_entry in commits:
        cid = c_entry["id"]
        graph.add_node(
            "Commit",
            cid,
            message=c_entry["message"],
            author=c_entry["author"],
            committed_at=c_entry["committed_at"],
        )
        graph.add_edge("INCLUDES", "Release", rel_id, "Commit", cid)
        for norm_path in c_entry["files"]:
            _ensure_file_node(norm_path)
            graph.add_edge("TOUCHES", "Commit", cid, "File", norm_path)

    # Merge auto-discovered Markdown ADRs, SARIF findings, and JUnit XML test suites
    merged_overlay: dict[str, Any] = {
        "decisions": list(overlay.get("decisions", [])),
        "findings": list(overlay.get("findings", [])),
        "doc_claims": list(overlay.get("doc_claims", [])),
        "test_suites": list(overlay.get("test_suites", [])),
        "artifacts": list(overlay.get("artifacts", [])),
    }

    if auto_adrs or adr_dirs:
        discovered = discover_markdown_adrs_and_docs(root, adr_dirs=adr_dirs or None)
        existing_dec_ids = {str(d["id"]) for d in merged_overlay["decisions"]}
        for d in discovered["decisions"]:
            if str(d["id"]) not in existing_dec_ids:
                merged_overlay["decisions"].append(d)
                existing_dec_ids.add(str(d["id"]))
        existing_dc_ids = {str(c["id"]) for c in merged_overlay["doc_claims"]}
        for c in discovered["doc_claims"]:
            if str(c["id"]) not in existing_dc_ids:
                merged_overlay["doc_claims"].append(c)
                existing_dc_ids.add(str(c["id"]))

    existing_f_ids = {str(f["id"]) for f in merged_overlay["findings"]}
    for sp in sarif_paths:
        for f in load_sarif_findings(sp, repo_root=root):
            if str(f["id"]) not in existing_f_ids:
                merged_overlay["findings"].append(f)
                existing_f_ids.add(str(f["id"]))

    # Ensure File nodes exist for every file referenced by overlay/imported entities
    referenced_paths: set[str] = set()
    for fn_entry in merged_overlay["findings"]:
        if fn_entry.get("target_file"):
            referenced_paths.add(str(fn_entry["target_file"]).replace("\\", "/"))
    for dc_entry in merged_overlay["doc_claims"]:
        for entry in dc_entry.get("targets", []):
            p = entry["file"] if isinstance(entry, dict) else entry
            referenced_paths.add(str(p).replace("\\", "/"))
    for ts_entry in merged_overlay["test_suites"]:
        for covered in ts_entry.get("covers", []):
            referenced_paths.add(str(covered).replace("\\", "/"))
    for art_entry in merged_overlay["artifacts"]:
        for dep in art_entry.get("derived_from", []):
            if dep.get("file"):
                referenced_paths.add(str(dep["file"]).replace("\\", "/"))
    for norm_path in sorted(referenced_paths):
        _ensure_file_node(norm_path)

    if junit_specs:
        known_files = [n.node_id for n in graph.nodes("File")]
        existing_ts_ids = {str(t["id"]) for t in merged_overlay["test_suites"]}
        for jp in junit_specs:
            for ts in load_junit_test_suites(jp, repo_files=known_files):
                if str(ts["id"]) not in existing_ts_ids:
                    merged_overlay["test_suites"].append(ts)
                    existing_ts_ids.add(str(ts["id"]))

    _apply_overlay_entities(graph, rel_id, merged_overlay)
    return graph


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
        **({"strict_evidence": True} if manifest.get("strict_evidence") is True else {}),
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

    _apply_overlay_entities(graph, release_id, manifest)
    return graph
