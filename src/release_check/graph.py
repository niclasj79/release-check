"""Typed release-evidence graph and Relate by Neo4j (.rl) execution adapter.

Supports three execution modes:
- ``relate-db`` Python SDK (native embedded ``.rl`` Cypher 25 engine)
- ``relate`` CLI subprocess (when the binary is on PATH)
- ``memory`` deterministic pure-Python graph evaluator (used automatically by
  ``--replay`` and on cold machines where Relate is not yet installed)

Also exports an idempotent Cypher 25 seed script so any user or hackathon judge
can materialize the exact graph inside ``relate --database demo.rl`` directly.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from release_check.importers import is_historical_reference

QUERY_ORDER: tuple[str, ...] = (
    "unwaived_blockers",
    "artifact_provenance_drift",
    "stale_doc_claims",
    "superseded_references",
    "untested_risk_surface",
    "blast_radius_summary",
)


@dataclass(frozen=True)
class Node:
    """One typed node in the release-readiness graph."""

    label: str
    node_id: str
    properties: dict[str, Any] = field(default_factory=dict)

    def canonical(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "id": self.node_id,
            "properties": dict(sorted(self.properties.items())),
        }


@dataclass(frozen=True)
class Edge:
    """One directed typed relationship between two graph nodes."""

    rel_type: str
    src_label: str
    src_id: str
    dst_label: str
    dst_id: str
    properties: dict[str, Any] = field(default_factory=dict)

    def canonical(self) -> dict[str, Any]:
        return {
            "type": self.rel_type,
            "src_label": self.src_label,
            "src_id": self.src_id,
            "dst_label": self.dst_label,
            "dst_id": self.dst_id,
            "properties": dict(sorted(self.properties.items())),
        }


def _cypher_literal(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_cypher_literal(item) for item in value) + "]"
    escaped = str(value).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
    return f"'{escaped}'"


def _cypher_props(props: dict[str, Any]) -> str:
    if not props:
        return ""
    pairs = [f"{k}: {_cypher_literal(v)}" for k, v in sorted(props.items())]
    return "{" + ", ".join(pairs) + "}"


class ReleaseGraph:
    """In-memory canonical representation of a release evidence graph."""

    def __init__(self, release_id: str, version: str = "") -> None:
        self.release_id = release_id
        self.version = version
        self._nodes: dict[tuple[str, str], Node] = {}
        self._edges: list[Edge] = []
        self._edge_keys: set[tuple[str, str, str, str, str]] = set()

    def add_node(self, label: str, node_id: str, **properties: Any) -> Node:
        props = dict(properties)
        if label == "DocClaim":
            props.setdefault("line_number", None)
            props.setdefault("line_text", str(props.get("claim_text", "")))
            props.setdefault("historical", is_historical_reference(
                str(props.get("doc_path", "")), str(props["line_text"])
            ))
            props.setdefault("section_references", [])
        props["id"] = node_id
        node = Node(label=label, node_id=node_id, properties=props)
        self._nodes[(label, node_id)] = node
        return node

    def add_edge(
        self,
        rel_type: str,
        src_label: str,
        src_id: str,
        dst_label: str,
        dst_id: str,
        **properties: Any,
    ) -> Edge:
        key = (rel_type, src_label, src_id, dst_label, dst_id)
        edge = Edge(
            rel_type=rel_type,
            src_label=src_label,
            src_id=src_id,
            dst_label=dst_label,
            dst_id=dst_id,
            properties=dict(properties),
        )
        if key not in self._edge_keys:
            self._edge_keys.add(key)
            self._edges.append(edge)
        return edge

    def nodes(self, label: str | None = None) -> list[Node]:
        items = [
            node
            for node in self._nodes.values()
            if label is None or node.label == label
        ]
        items.sort(key=lambda n: (n.label, n.node_id))
        return items

    def get_node(self, label: str, node_id: str) -> Node | None:
        return self._nodes.get((label, node_id))

    def edges(self, rel_type: str | None = None) -> list[Edge]:
        items = [
            edge
            for edge in self._edges
            if rel_type is None or edge.rel_type == rel_type
        ]
        items.sort(
            key=lambda e: (e.rel_type, e.src_label, e.src_id, e.dst_label, e.dst_id)
        )
        return items

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "release-check-graph/1",
            "release_id": self.release_id,
            "version": self.version,
            "nodes": [n.canonical() for n in self.nodes()],
            "edges": [e.canonical() for e in self.edges()],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReleaseGraph:
        graph = cls(
            release_id=str(data["release_id"]),
            version=str(data.get("version", "")),
        )
        for n in data.get("nodes", []):
            props = dict(n.get("properties") or {})
            props.pop("id", None)
            graph.add_node(str(n["label"]), str(n["id"]), **props)
        for e in data.get("edges", []):
            graph.add_edge(
                str(e["type"]),
                str(e["src_label"]),
                str(e["src_id"]),
                str(e["dst_label"]),
                str(e["dst_id"]),
                **dict(e.get("properties") or {}),
            )
        return graph

    def graph_digest(self) -> str:
        """Deterministic SHA-256 over the canonical sorted graph JSON."""
        raw = json.dumps(
            self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return "sha256:" + hashlib.sha256(raw).hexdigest()

    def save_snapshot(self, path: str | Path) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(self.to_dict(), sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return out

    @classmethod
    def load_snapshot(cls, path: str | Path) -> ReleaseGraph:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_relate_db(
        cls,
        db_path: str | Path,
        *,
        release_id: str | None = None,
    ) -> ReleaseGraph:
        """Load a canonical ReleaseGraph read-only from an existing Relate ``.rl`` file."""
        path = Path(db_path)
        if not path.is_file():
            raise FileNotFoundError(f"Relate database file not found: {path}")
        try:
            import relate  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Reading a Relate .rl database requires `relate-db`. "
                "Install with `pip install -e \".[relate]\"` (or `pip install relate-db`), "
                "or run against fixture_repo/ or a Git repo with `--replay`."
            ) from exc

        conn = relate.connect(str(path), read_only=True)
        try:
            rel_rows = conn.execute(
                "MATCH (r:Release) RETURN r.id AS id, r.version AS version ORDER BY r.id ASC"
            ).data()
            if not rel_rows:
                raise ValueError(f"No :Release node found in Relate database: {path}")
            if release_id is not None:
                matched = [r for r in rel_rows if str(r.get("id", "")) == release_id]
                if not matched:
                    available = [str(r.get("id", "")) for r in rel_rows]
                    raise ValueError(
                        f"Release {release_id!r} not found in {path}; available: {available}"
                    )
                chosen = matched[0]
            else:
                if len(rel_rows) > 1:
                    available = [str(r.get("id", "")) for r in rel_rows]
                    raise ValueError(
                        f"Multiple :Release nodes in {path} ({available}); pass --release-id"
                    )
                chosen = rel_rows[0]

            graph = cls(
                release_id=str(chosen["id"]),
                version=str(chosen.get("version") or ""),
            )
            node_rows = conn.execute(
                "MATCH (n) RETURN labels(n) AS labels, properties(n) AS props"
            ).data()
            for row in node_rows:
                labels = list(row.get("labels") or [])
                props = dict(row.get("props") or {})
                if not labels or "id" not in props:
                    continue
                nid = str(props.pop("id"))
                graph.add_node(str(labels[0]), nid, **props)

            edge_rows = conn.execute(
                "MATCH (a)-[r]->(b) "
                "RETURN type(r) AS rel_type, labels(a) AS src_labels, a.id AS src_id, "
                "labels(b) AS dst_labels, b.id AS dst_id, properties(r) AS props"
            ).data()
            for row in edge_rows:
                s_labels = list(row.get("src_labels") or [])
                d_labels = list(row.get("dst_labels") or [])
                if not s_labels or not d_labels:
                    continue
                graph.add_edge(
                    str(row["rel_type"]),
                    str(s_labels[0]),
                    str(row["src_id"]),
                    str(d_labels[0]),
                    str(row["dst_id"]),
                    **dict(row.get("props") or {}),
                )
            return graph
        finally:
            conn.close()

    def export_cypher_seed(self) -> str:
        """Emit an idempotent Cypher 25 seed script for Relate by Neo4j (.rl)."""
        lines = [
            f"// Release Check Cypher 25 seed for release {self.release_id}",
            f"// Graph digest: {self.graph_digest()}",
            "MATCH (n) DETACH DELETE n;",
        ]
        for node in self.nodes():
            lines.append(f"CREATE (:{node.label} {_cypher_props(node.properties)});")
        for edge in self.edges():
            rel_props = f" {_cypher_props(edge.properties)}" if edge.properties else ""
            lines.append(
                f"MATCH (a:{edge.src_label} {{id: {_cypher_literal(edge.src_id)}}}), "
                f"(b:{edge.dst_label} {{id: {_cypher_literal(edge.dst_id)}}}) "
                f"CREATE (a)-[:{edge.rel_type}{rel_props}]->(b);"
            )
        return "\n".join(lines) + "\n"


def default_queries_dir() -> Path:
    """Locate the package's bundled ``queries/`` directory (wheel or source checkout)."""
    packaged = Path(__file__).resolve().parent / "queries"
    if packaged.is_dir():
        return packaged
    pkg_root = Path(__file__).resolve().parents[2]
    return pkg_root / "queries"


def load_query_manifest(queries_dir: Path | None = None) -> list[dict[str, str]]:
    """Return metadata, SHA-256 digests, and Cypher 25 text for all six queries."""
    qdir = queries_dir or default_queries_dir()
    out: list[dict[str, str]] = []
    for name in QUERY_ORDER:
        qpath = qdir / f"{name}.cypher"
        text = qpath.read_text(encoding="utf-8")
        digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        out.append(
            {
                "name": name,
                "file": f"queries/{name}.cypher",
                "sha256": digest,
                "cypher": text,
            }
        )
    return out


class RelateGraphStore:
    """Executes the six Release Check decision queries over Relate or memory.

    Backend selection (``backend='auto'``):
    1. If ``replay=True`` -> deterministic ``memory`` evaluator.
    2. Else if ``relate`` Python package (``relate-db``) is importable -> native
       ``.rl`` Relate database execution of ``queries/*.cypher``.
    3. Else if ``relate`` CLI is on PATH -> ``relate --database <path.rl> --json``.
    4. Else -> deterministic ``memory`` evaluator (zero-install cold fallback).
    """

    def __init__(
        self,
        graph: ReleaseGraph,
        *,
        db_path: str | Path | None = None,
        read_only_db: str | Path | None = None,
        backend: str = "auto",
        replay: bool = False,
        queries_dir: Path | None = None,
    ) -> None:
        self.graph = graph
        self.db_path = Path(db_path) if db_path is not None else None
        self.read_only_db = Path(read_only_db) if read_only_db is not None else None
        self.queries_dir = queries_dir or default_queries_dir()
        self.replay = replay
        self.backend = self._resolve_backend(
            backend,
            replay,
            has_disk_db=(self.db_path is not None or self.read_only_db is not None),
        )
        self._relate_conn: Any = None
        if self.backend == "relate-sdk":
            if self.read_only_db is not None:
                self._open_relate_sdk_readonly()
            else:
                self._seed_relate_sdk()
        elif self.backend == "relate-cli":
            if self.read_only_db is not None:
                self.db_path = self.read_only_db
            else:
                self._seed_relate_cli()

    @staticmethod
    def _resolve_backend(requested: str, replay: bool, *, has_disk_db: bool = True) -> str:
        if replay or requested == "memory":
            return "memory"
        if requested not in ("auto", "relate", "memory"):
            raise ValueError(f"unsupported backend {requested!r}; expected auto, relate, or memory")
        try:
            import relate  # type: ignore[import-not-found]  # noqa: F401
            return "relate-sdk"
        except ImportError:
            pass
        if shutil.which("relate") is not None and (requested == "relate" or has_disk_db):
            return "relate-cli"
        if requested == "relate":
            raise RuntimeError(
                "Relate backend requested, but neither `relate-db` Python package "
                "nor `relate` CLI binary is installed on PATH."
            )
        return "memory"

    def _open_relate_sdk_readonly(self) -> None:
        import relate  # type: ignore[import-not-found]

        if self.read_only_db is None or not self.read_only_db.is_file():
            raise FileNotFoundError(f"Relate database file not found: {self.read_only_db}")
        self._relate_conn = relate.connect(str(self.read_only_db), read_only=True)

    def _seed_relate_sdk(self) -> None:
        import relate  # type: ignore[import-not-found]

        if self.db_path is not None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            target = str(self.db_path)
        else:
            target = ":memory:"
        self._relate_conn = relate.connect(target, read_only=False)
        conn = self._relate_conn
        prev_autocommit = getattr(conn, "autocommit", True)
        try:
            if hasattr(conn, "autocommit"):
                conn.autocommit = False
            cur = conn.execute("MATCH (n) DETACH DELETE n")
            if hasattr(cur, "close"):
                cur.close()

            nodes_by_label: dict[str, list[dict[str, Any]]] = {}
            for node in self.graph.nodes():
                nodes_by_label.setdefault(node.label, []).append(node.properties)
            for label in sorted(nodes_by_label):
                idx_cur = conn.execute(
                    f"CREATE INDEX idx_{label.lower()}_id IF NOT EXISTS "
                    f"FOR (n:{label}) ON (n.id)"
                )
                if hasattr(idx_cur, "close"):
                    idx_cur.close()
            for label, rows in nodes_by_label.items():
                cur = conn.execute(
                    f"UNWIND $rows AS row CREATE (n:{label}) SET n = row",
                    {"rows": rows},
                )
                if hasattr(cur, "close"):
                    cur.close()

            edges_by_sig: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
            for edge in self.graph.edges():
                edges_by_sig.setdefault(
                    (edge.rel_type, edge.src_label, edge.dst_label), []
                ).append(
                    {"src": edge.src_id, "dst": edge.dst_id, "props": edge.properties}
                )
            for (rel_type, src_label, dst_label), rows in edges_by_sig.items():
                cur = conn.execute(
                    f"UNWIND $rows AS row "
                    f"MATCH (a:{src_label} {{id: row.src}}), (b:{dst_label} {{id: row.dst}}) "
                    f"CREATE (a)-[r:{rel_type}]->(b) SET r = row.props",
                    {"rows": rows},
                )
                if hasattr(cur, "close"):
                    cur.close()

            if hasattr(conn, "commit"):
                conn.commit()
        except Exception:
            if hasattr(conn, "rollback"):
                conn.rollback()
            raise
        finally:
            if hasattr(conn, "autocommit"):
                conn.autocommit = prev_autocommit
        if hasattr(conn, "flush"):
            conn.flush()

    def close(self) -> None:
        """Close any open native Relate connection cleanly."""
        if self._relate_conn is not None:
            try:
                if (
                    self.read_only_db is None
                    and hasattr(self._relate_conn, "flush")
                    and not getattr(self._relate_conn, "closed", False)
                ):
                    self._relate_conn.flush()
            finally:
                try:
                    self._relate_conn.close()
                finally:
                    self._relate_conn = None

    def __enter__(self) -> RelateGraphStore:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _seed_relate_cli(self) -> None:
        if self.db_path is None:
            raise RuntimeError("relate-cli backend requires a file path for --db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        for stmt in self.graph.export_cypher_seed().splitlines():
            clean = stmt.strip()
            if clean and not clean.startswith("//"):
                subprocess.run(
                    ["relate", "--database", str(self.db_path), "-c", clean],
                    check=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )

    def run_query(self, query_name: str) -> list[dict[str, Any]]:
        rows = self._execute_query(query_name)
        if query_name == "superseded_references":
            contexts: dict[str, list[list[str]]] = {}
            pairs = self._live_supersession_pairs()
            for row in rows:
                old_id = row["superseded_decision_id"]
                if old_id not in contexts:
                    contexts[old_id] = supersession_context(self.graph, old_id, pairs=pairs)
                row["context_chains"] = contexts[old_id]
        return rows

    def _live_supersession_pairs(self) -> list[tuple[str, str]] | None:
        """(successor, old) pairs from the live Relate connection (sees what-if mutations)."""
        if self.backend != "relate-sdk":
            return None
        cur = self._relate_conn.execute(
            "MATCH (n:Decision)-[:SUPERSEDES]->(o:Decision) RETURN n.id AS new_id, o.id AS old_id"
        )
        try:
            rows = [dict(r) for r in cur.data()] if hasattr(cur, "data") else []
        finally:
            if hasattr(cur, "close"):
                cur.close()
        return [(str(r["new_id"]), str(r["old_id"])) for r in rows]

    def _execute_query(self, query_name: str) -> list[dict[str, Any]]:
        if query_name not in QUERY_ORDER:
            raise ValueError(f"unknown decision query: {query_name!r}")
        if self.backend == "relate-sdk":
            cypher = (self.queries_dir / f"{query_name}.cypher").read_text(encoding="utf-8")
            cur = self._relate_conn.execute(cypher, {"release_id": self.graph.release_id})
            try:
                if hasattr(cur, "data"):
                    return [dict(r) for r in cur.data()]
                cols = [d[0] for d in (cur.description or [])]
                return [
                    dict(r) if isinstance(r, dict) else dict(zip(cols, r))
                    for r in cur.fetchall()
                ]
            finally:
                if hasattr(cur, "close"):
                    cur.close()
        if self.backend == "relate-cli":
            cypher = (self.queries_dir / f"{query_name}.cypher").read_text(encoding="utf-8")
            proc = subprocess.run(
                [
                    "relate",
                    "--database",
                    str(self.db_path),
                    "--read-only",
                    "--json",
                    "--param",
                    f"release_id={self.graph.release_id}",
                    "-c",
                    cypher,
                ],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            parsed = json.loads(proc.stdout or "[]")
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict):
                if "data" in parsed:
                    return list(parsed["data"])
                if "rows" in parsed:
                    return list(parsed["rows"])
            return []
        return self._run_memory_query(query_name)

    def _run_memory_query(self, query_name: str) -> list[dict[str, Any]]:
        """Deterministic evaluator mirroring the six queries/*.cypher specs.

        Used by ``--replay`` and on cold machines without ``relate-db``; verified
        for row/column/path parity against ``relate-db 1.5.0`` in the test suite.
        """
        g = self.graph
        rel_id = g.release_id

        # Precompute release -> commits -> files adjacency
        commit_ids = {
            e.dst_id
            for e in g.edges("INCLUDES")
            if e.src_label == "Release" and e.src_id == rel_id and e.dst_label == "Commit"
        }
        commit_file_pairs: list[tuple[str, str]] = sorted(
            {
                (e.src_id, e.dst_id)
                for e in g.edges("TOUCHES")
                if e.src_label == "Commit" and e.src_id in commit_ids and e.dst_label == "File"
            }
        )
        touched_files = {f_id for _, f_id in commit_file_pairs}

        # Superseded decisions and superseded doc claims
        superseded_decisions = {
            e.dst_id
            for e in g.edges("SUPERSEDES")
            if e.src_label == "Decision" and e.dst_label == "Decision"
        }
        superseded_claims = {
            e.dst_id
            for e in g.edges("SUPERSEDES")
            if e.src_label == "DocClaim" and e.dst_label == "DocClaim"
        }

        if query_name == "unwaived_blockers":
            rel_node = g.get_node("Release", rel_id)
            rel_created_at = str(rel_node.properties.get("created_at", "")) if rel_node else ""
            expired_decisions = {
                n.node_id
                for n in g.nodes("Decision")
                if n.properties.get("expires_at")
                and rel_created_at
                and str(n.properties.get("expires_at")) < rel_created_at
            }
            actively_waived = {
                e.dst_id
                for e in g.edges("WAIVES")
                if e.src_label == "Decision"
                and e.dst_label == "Finding"
                and e.src_id not in superseded_decisions
                and e.src_id not in expired_decisions
            }
            hits: list[dict[str, Any]] = []
            seen: set[tuple[str, str, str]] = set()
            for e in g.edges("FLAGS"):
                if e.src_label != "Finding" or e.dst_label != "File":
                    continue
                if e.dst_id not in touched_files or e.src_id in actively_waived:
                    continue
                finding = g.get_node("Finding", e.src_id)
                file_node = g.get_node("File", e.dst_id)
                if finding is None or file_node is None:
                    continue
                sev = str(finding.properties.get("severity", "")).lower()
                if sev not in ("critical", "high"):
                    continue
                for cid, fid in commit_file_pairs:
                    if fid != e.dst_id:
                        continue
                    key = (finding.node_id, fid, cid)
                    if key in seen:
                        continue
                    seen.add(key)
                    hits.append(
                        {
                            "finding_id": finding.node_id,
                            "severity": sev,
                            "title": str(finding.properties.get("title", "")),
                            "file_path": str(file_node.properties.get("path", fid)),
                            "commit_id": cid,
                            "path": [
                                f"Release:{rel_id}",
                                f"Commit:{cid}",
                                f"File:{file_node.properties.get('path', fid)}",
                                f"Finding:{finding.node_id}",
                            ],
                        }
                    )
            hits.sort(key=lambda r: (r["severity"], r["finding_id"], r["file_path"], r["commit_id"]))
            return hits

        if query_name == "artifact_provenance_drift":
            built_artifacts = {
                e.dst_id
                for e in g.edges("BUILDS")
                if e.src_label == "Release" and e.src_id == rel_id and e.dst_label == "Artifact"
            }
            hits = []
            for e in g.edges("DERIVES_FROM"):
                if e.src_label != "Artifact" or e.src_id not in built_artifacts or e.dst_label != "File":
                    continue
                art = g.get_node("Artifact", e.src_id)
                file_node = g.get_node("File", e.dst_id)
                if art is None or file_node is None:
                    continue
                input_sha = str(e.properties.get("input_sha256", ""))
                current_sha = str(file_node.properties.get("sha256", ""))
                if input_sha != current_sha:
                    fpath = str(file_node.properties.get("path", file_node.node_id))
                    hits.append(
                        {
                            "artifact_id": art.node_id,
                            "artifact_name": str(art.properties.get("name", art.node_id)),
                            "file_path": fpath,
                            "artifact_input_sha256": input_sha,
                            "current_file_sha256": current_sha,
                            "path": [
                                f"Release:{rel_id}",
                                f"Artifact:{art.node_id}",
                                f"File:{fpath}",
                            ],
                        }
                    )
            hits.sort(key=lambda r: (r["artifact_id"], r["file_path"]))
            return hits

        if query_name == "stale_doc_claims":
            hits = []
            seen_s: set[tuple[str, str, str]] = set()
            for e in g.edges("DOCUMENTS"):
                if e.src_label != "DocClaim" or e.dst_label != "File":
                    continue
                if e.src_id in superseded_claims or e.dst_id not in touched_files:
                    continue
                claim = g.get_node("DocClaim", e.src_id)
                file_node = g.get_node("File", e.dst_id)
                if claim is None or file_node is None:
                    continue
                verified_at = str(claim.properties.get("verified_at", ""))
                edge_sha = e.properties.get("source_sha")
                source_sha = str(
                    edge_sha if edge_sha is not None else claim.properties.get("source_sha", "")
                )
                file_sha = str(file_node.properties.get("sha256", ""))
                fpath = str(file_node.properties.get("path", file_node.node_id))
                for cid, fid in commit_file_pairs:
                    if fid != e.dst_id:
                        continue
                    commit = g.get_node("Commit", cid)
                    if commit is None:
                        continue
                    committed_at = str(commit.properties.get("committed_at", ""))
                    if committed_at > verified_at or (source_sha and source_sha != file_sha):
                        key = (claim.node_id, fpath, cid)
                        if key in seen_s:
                            continue
                        seen_s.add(key)
                        hits.append(
                            {
                                "claim_id": claim.node_id,
                                "doc_path": str(claim.properties.get("doc_path", "")),
                                "claim_text": str(claim.properties.get("claim_text", "")),
                                "verified_at": verified_at,
                                "file_path": fpath,
                                "commit_id": cid,
                                "committed_at": committed_at,
                                "path": [
                                    f"DocClaim:{claim.node_id}",
                                    f"File:{fpath}",
                                    f"Commit:{cid}",
                                    f"Release:{rel_id}",
                                ],
                            }
                        )
            hits.sort(key=lambda r: (r["claim_id"], r["file_path"], r["commit_id"]))
            return hits

        if query_name == "superseded_references":
            superseding_of: dict[str, list[str]] = {}
            for e in g.edges("SUPERSEDES"):
                if e.src_label == "Decision" and e.dst_label == "Decision":
                    superseding_of.setdefault(e.dst_id, []).append(e.src_id)

            hits = []
            for e in g.edges("REFERENCES"):
                if e.src_label != "DocClaim" or e.dst_label != "Decision":
                    continue
                if e.src_id in superseded_claims:
                    continue
                claim = g.get_node("DocClaim", e.src_id)
                old_dec = g.get_node("Decision", e.dst_id)
                if claim is None or old_dec is None:
                    continue
                successors = [g.get_node("Decision", did) for did in sorted(superseding_of.get(old_dec.node_id, []))]
                successors = [n for n in successors if n is not None]
                if not successors:
                    continue
                prefix = old_dec.node_id + "\u00a7"
                cited_sections = [s for s in claim.properties.get("section_references", []) if s.startswith(prefix)]
                replacement_sections = [s for n in successors for s in n.properties.get("section_references", []) if s.startswith(prefix)]
                if claim.properties.get("historical", False):
                    classification = "historical"
                elif cited_sections:
                    classification = "clause_match" if set(cited_sections) & set(replacement_sections) else "clause_untouched"
                elif len(successors) > 1 or replacement_sections:
                    classification = "partial_review"
                else:
                    classification = "superseded_single"
                hold = classification in {"superseded_single", "clause_match"}
                single = successors[0] if len(successors) == 1 else None
                hits.append({
                    "claim_id": claim.node_id,
                    "doc_path": str(claim.properties.get("doc_path", "")),
                    "line_number": claim.properties.get("line_number"),
                    "line_text": str(claim.properties.get("line_text", "")),
                    "superseded_decision_id": old_dec.node_id,
                    "superseded_decision_title": str(old_dec.properties.get("title", "")),
                    "superseding_decision_id": single.node_id if single else "",
                    "superseding_decision_title": str(single.properties.get("title", "")) if single else "",
                    "replaced_by": [n.node_id for n in successors],
                    "direct_successor_titles": [str(n.properties.get("title", "")) for n in successors],
                    "cited_sections": cited_sections,
                    "replacement_sections": replacement_sections,
                    "classification": classification,
                    "hold": hold,
                    "disposition": "HOLD" if hold else "review candidate",
                    "path": [f"DocClaim:{claim.node_id}", f"Decision:{old_dec.node_id}"] + ([f"Decision:{single.node_id}"] if single else []),
                })
            hits.sort(key=lambda r: (r["claim_id"], r["superseded_decision_id"]))
            return hits

        if query_name == "untested_risk_surface":
            covered_by_passing = set()
            for e in g.edges("COVERS"):
                if e.src_label != "TestSuite" or e.dst_label != "File":
                    continue
                suite = g.get_node("TestSuite", e.src_id)
                if suite is not None and str(suite.properties.get("status", "")).lower() == "passed":
                    covered_by_passing.add(e.dst_id)
            hits = []
            seen_u: set[tuple[str, str]] = set()
            for cid, fid in commit_file_pairs:
                file_node = g.get_node("File", fid)
                if file_node is None:
                    continue
                risk_tier = str(file_node.properties.get("risk_tier", "low")).lower()
                if risk_tier != "high" or fid in covered_by_passing:
                    continue
                fpath = str(file_node.properties.get("path", fid))
                key = (fpath, cid)
                if key in seen_u:
                    continue
                seen_u.add(key)
                hits.append(
                    {
                        "file_path": fpath,
                        "risk_tier": risk_tier,
                        "commit_id": cid,
                        "path": [
                            f"Release:{rel_id}",
                            f"Commit:{cid}",
                            f"File:{fpath}",
                        ],
                    }
                )
            hits.sort(key=lambda r: (r["file_path"], r["commit_id"]))
            return hits

        # blast_radius_summary
        symbols = {
            e.dst_id
            for e in g.edges("DEFINES")
            if e.src_label == "File" and e.src_id in touched_files and e.dst_label == "Symbol"
        }
        artifacts = {
            e.dst_id
            for e in g.edges("BUILDS")
            if e.src_label == "Release" and e.src_id == rel_id and e.dst_label == "Artifact"
        }
        return [
            {
                "release_id": rel_id,
                "commits": len(commit_ids),
                "files": len(touched_files),
                "symbols": len(symbols),
                "doc_claims": len(g.nodes("DocClaim")),
                "test_suites": len(g.nodes("TestSuite")),
                "findings": len(g.nodes("Finding")),
                "decisions": len(g.nodes("Decision")),
                "artifacts": len(artifacts),
            }
        ]


def supersession_context(
    graph: ReleaseGraph,
    decision_id: str,
    max_hops: int = 16,
    *,
    pairs: list[tuple[str, str]] | None = None,
) -> list[list[str]]:
    """Bounded, cycle-safe lineage for context only; never a governing claim."""
    successors: dict[str, list[str]] = {}
    if pairs is None:
        pairs = [
            (edge.src_id, edge.dst_id)
            for edge in graph.edges("SUPERSEDES")
            if edge.src_label == edge.dst_label == "Decision"
        ]
    for new_id, old_id in pairs:
        successors.setdefault(old_id, []).append(new_id)
    chains: list[list[str]] = []
    stack = [[decision_id]]
    while stack:
        trail = stack.pop()
        next_ids = sorted(n for n in successors.get(trail[-1], []) if n not in trail)
        if not next_ids or len(trail) - 1 >= max_hops:
            if len(trail) > 1:
                chains.append(trail)
            continue
        stack.extend(trail + [n] for n in next_ids)
    return sorted(chains)


def extract_minimal_proof_graph(
    graph: ReleaseGraph,
    report: dict[str, Any],
) -> tuple[ReleaseGraph, dict[str, Any]]:
    """Extract a minimal causal proof subgraph reproducing every hazard hit in ``report``.

    Keeps the ``Release`` node, every node appearing on any hazard hit path,
    causal waiver/supersession context for surfaced findings, and one passing
    ``TestSuite`` per kept high-risk file that is *not* flagged as untested (so
    re-evaluating the minimal proof store yields the exact same verdict and
    5-check summary with far fewer nodes and edges).
    """
    kept_nodes: set[tuple[str, str]] = {("Release", graph.release_id)}
    untested_files: set[str] = set()
    surfaced_findings: set[str] = set()

    for check_name, check_data in (report.get("checks") or {}).items():
        for hit in (check_data.get("hits") or []) + (check_data.get("review_candidates") or []):
            if check_name == "superseded_references":
                kept_nodes.update(("Decision", did) for did in hit.get("replaced_by", []))
                for chain in hit.get("context_chains", []):
                    kept_nodes.update(("Decision", did) for did in chain)
            if check_name == "untested_risk_surface" and hit.get("file_path"):
                untested_files.add(str(hit["file_path"]))
            if check_name == "unwaived_blockers" and hit.get("finding_id"):
                surfaced_findings.add(str(hit["finding_id"]))
            for token in hit.get("path") or []:
                if ":" in token:
                    lbl, nid = token.split(":", 1)
                    if graph.get_node(lbl, nid) is not None:
                        kept_nodes.add((lbl, nid))

    # Keep the evidence each rule's presence check reads, so a rule that was
    # checked in the full release is still checked (PASS) in the proof. Without
    # this a strict clean GO would re-evaluate as HOLD (all rules UNKNOWN).
    from release_check.verdict import (  # local import: verdict imports this module
        _evidence_present,
        release_artifact_witnesses,
        release_finding_paths,
    )

    def _trial() -> ReleaseGraph:
        trial = ReleaseGraph(release_id=graph.release_id, version=graph.version)
        for node in graph.nodes():
            if (node.label, node.node_id) in kept_nodes:
                trial.add_node(node.label, node.node_id, **{k: v for k, v in node.properties.items() if k != "id"})
        for edge in graph.edges():
            if (edge.src_label, edge.src_id) in kept_nodes and (edge.dst_label, edge.dst_id) in kept_nodes:
                trial.add_edge(edge.rel_type, edge.src_label, edge.src_id, edge.dst_label, edge.dst_id, **edge.properties)
        return trial

    release_node = graph.get_node("Release", graph.release_id)
    sarif_supplied = bool(release_node and release_node.properties.get("sarif_supplied") is True)
    states = report.get("evidence_states") or {}
    for rule in ("unwaived_blockers", "artifact_provenance_drift", "stale_doc_claims",
                 "superseded_references", "untested_risk_surface"):
        if states.get(rule, "UNKNOWN") == "UNKNOWN" or _evidence_present(_trial(), rule, sarif_supplied):
            continue
        if rule == "unwaived_blockers":
            paths = release_finding_paths(graph)
            if paths:
                fid, cid, fpath = paths[0]
                kept_nodes.update({("Finding", fid), ("Commit", cid), ("File", fpath), ("Release", graph.release_id)})
                surfaced_findings.add(fid)  # keeps its waiver lineage so it stays non-hit
        elif rule == "artifact_provenance_drift":
            pairs = release_artifact_witnesses(graph)
            if pairs:
                kept_nodes.update({("Artifact", pairs[0][0]), ("File", pairs[0][1])})
        elif rule == "stale_doc_claims":
            documented: dict[str, list[str]] = {}
            for e in graph.edges("DOCUMENTS"):
                documented.setdefault(e.src_id, []).append(e.dst_id)
            superseded = {e.dst_id for e in graph.edges("SUPERSEDES") if e.dst_label == "DocClaim"}
            claims = [
                n.node_id for n in graph.nodes("DocClaim")
                if n.node_id in documented and str(n.properties.get("verified_at", ""))
            ]
            claims.sort(key=lambda c: (c in superseded, c))
            if claims:
                kept_nodes.add(("DocClaim", claims[0]))
                kept_nodes.add(("File", documented[claims[0]][0]))
                if claims[0] in superseded:  # keep its superseders so it is not newly active
                    kept_nodes.update(
                        ("DocClaim", e.src_id) for e in graph.edges("SUPERSEDES")
                        if e.dst_label == "DocClaim" and e.dst_id == claims[0]
                    )
        elif rule == "superseded_references":
            involved = {e.src_id for e in graph.edges("SUPERSEDES")} | {e.dst_id for e in graph.edges("SUPERSEDES")}
            referenced = {e.dst_id for e in graph.edges("REFERENCES")}
            decs = sorted(
                (n.node_id for n in graph.nodes("Decision")),
                key=lambda d: (d in referenced, d in involved, d),
            )
            if decs:
                kept_nodes.add(("Decision", decs[0]))
        elif rule == "untested_risk_surface":
            covers = sorted((e.src_id, e.dst_id) for e in graph.edges("COVERS") if e.src_label == "TestSuite")
            if covers:
                kept_nodes.update({("TestSuite", covers[0][0]), ("File", covers[0][1])})

    # Preserve revoked/expired waiver lineage for surfaced findings so explain() stays causal
    superseding_of: dict[str, list[str]] = {}
    for e in graph.edges("SUPERSEDES"):
        if e.src_label == "Decision" and e.dst_label == "Decision":
            superseding_of.setdefault(e.dst_id, []).append(e.src_id)

    decision_queue: list[str] = []
    for e in graph.edges("WAIVES"):
        if e.src_label == "Decision" and e.dst_label == "Finding" and e.dst_id in surfaced_findings:
            kept_nodes.add(("Decision", e.src_id))
            decision_queue.append(e.src_id)

    seen_dec: set[str] = set()
    while decision_queue:
        did = decision_queue.pop()
        if did in seen_dec:
            continue
        seen_dec.add(did)
        for sup_id in superseding_of.get(did, []):
            kept_nodes.add(("Decision", sup_id))
            decision_queue.append(sup_id)

    # Preserve one passing TestSuite for each kept high-risk File that passed coverage
    passing_suites = {
        n.node_id
        for n in graph.nodes("TestSuite")
        if str(n.properties.get("status", "")).lower() == "passed"
    }
    passing_cover_by_file: dict[str, list[str]] = {}
    for e in graph.edges("COVERS"):
        if e.src_label == "TestSuite" and e.src_id in passing_suites and e.dst_label == "File":
            passing_cover_by_file.setdefault(e.dst_id, []).append(e.src_id)

    for lbl, nid in list(kept_nodes):
        if lbl != "File" or nid in untested_files:
            continue
        fnode = graph.get_node("File", nid)
        if fnode is None or str(fnode.properties.get("risk_tier", "low")).lower() != "high":
            continue
        suites = sorted(passing_cover_by_file.get(nid, []))
        if suites:
            kept_nodes.add(("TestSuite", suites[0]))

    proof = ReleaseGraph(release_id=graph.release_id, version=graph.version)
    for node in graph.nodes():
        if (node.label, node.node_id) in kept_nodes:
            props = {k: v for k, v in node.properties.items() if k != "id"}
            proof.add_node(node.label, node.node_id, **props)

    for edge in graph.edges():
        if (edge.src_label, edge.src_id) in kept_nodes and (edge.dst_label, edge.dst_id) in kept_nodes:
            proof.add_edge(
                edge.rel_type,
                edge.src_label,
                edge.src_id,
                edge.dst_label,
                edge.dst_id,
                **edge.properties,
            )

    full_nodes = len(graph.nodes())
    full_edges = len(graph.edges())
    proof_nodes = len(proof.nodes())
    proof_edges = len(proof.edges())
    reduction_pct = (
        round((1.0 - (proof_nodes + proof_edges) / max(1, full_nodes + full_edges)) * 100.0, 1)
    )
    meta = {
        "full_nodes": full_nodes,
        "full_edges": full_edges,
        "proof_nodes": proof_nodes,
        "proof_edges": proof_edges,
        "reduction_pct": reduction_pct,
        "proof_graph_digest": proof.graph_digest(),
    }
    return proof, meta

