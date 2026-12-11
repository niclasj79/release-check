"""Read-only MCP server (stdio, JSON-RPC 2.0, newline-delimited) for Release Check.

Exposes three tools. None of them can change a release: no tool writes the
``.rl`` file, adds or clears a waiver, or edits evidence. ``what_if`` is the
only hypothetical and it always runs inside a Relate transaction that rolls
back; the file SHA-256 before and after is reported as proof.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from release_check.analyze import explain_entity
from release_check.cli import EXIT_CODES
from release_check.graph import ReleaseGraph
from release_check.simulate import simulate_what_if
from release_check.verdict import evaluate_release

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "release-check", "version": "0.1.0"}

_BOUNDARY = (
    "READ-ONLY: this tool never writes the .rl file, never adds or clears a waiver, "
    "and never edits evidence. The agent cannot change the release through it."
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "release_check",
        "description": (
            "Compute the GO / HOLD / NO_GO verdict for a Relate .rl release graph. "
            "Returns verdict, exit code, evidence_states, hazard counts and review count. "
            + _BOUNDARY
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Path to a release .rl file."},
                "policy": {"type": "string", "description": "Optional path to a policy JSON file (read only)."},
            },
            "required": ["target"],
            "additionalProperties": False,
        },
    },
    {
        "name": "explain",
        "description": (
            "Explain why one entity (id or Label:id) affects the verdict: its edges, causal "
            "notes and hazard involvement. " + _BOUNDARY
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Path to a release .rl file."},
                "entity_id": {"type": "string", "description": "Node id, or Label:id."},
            },
            "required": ["target", "entity_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "what_if",
        "description": (
            "Hypothetical only: show the verdict before and after revoking a decision, waiving a "
            "finding, passing a suite or rebuilding an artifact. Runs in a Relate transaction that "
            "ALWAYS rolls back; reports the .rl SHA-256 before and after as proof nothing changed. "
            "The result is not a real waiver and does not make the release shippable. " + _BOUNDARY
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Path to a release .rl file."},
                "revoke_decision": {"type": "string", "description": "Decision id to hypothetically revoke."},
                "waive_finding": {"type": "string", "description": "Finding id to hypothetically waive."},
                "pass_suite": {"type": "string", "description": "TestSuite id to hypothetically mark passed."},
                "rebuild_artifact": {"type": "string", "description": "Artifact id to hypothetically rebuild."},
            },
            "required": ["target"],
            "additionalProperties": False,
        },
    },
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_rl(target: Any) -> tuple[ReleaseGraph, Path]:
    if not isinstance(target, str) or not target:
        raise ValueError("target is required (path to a .rl file)")
    path = Path(target)
    if not path.is_file():
        raise ValueError(f"target not found: {target}")
    if path.suffix != ".rl":
        raise ValueError(f"target must be a Relate .rl file, got: {target}")
    return ReleaseGraph.from_relate_db(path), path


def _tool_release_check(args: dict[str, Any]) -> dict[str, Any]:
    graph, path = _load_rl(args.get("target"))
    policy = None
    if args.get("policy"):
        doc = json.loads(Path(args["policy"]).read_text(encoding="utf-8"))
        policy = doc if isinstance(doc, dict) else None
    report = evaluate_release(graph, read_only_db=path, backend="auto", policy=policy)
    review = report["checks"].get("superseded_references", {}).get("review_count", 0)
    return {
        "release_id": report["release_id"],
        "verdict": report["verdict"],
        "exit_code": EXIT_CODES.get(report["verdict"], 1),
        "evidence_states": report["evidence_states"],
        "not_checked": report["not_checked"],
        "hazards": report["summary"],
        "review_count": review,
        "backend": report["backend"],
        "graph_digest": report["graph_digest"],
    }


def _tool_explain(args: dict[str, Any]) -> dict[str, Any]:
    graph, path = _load_rl(args.get("target"))
    entity = args.get("entity_id")
    if not isinstance(entity, str) or not entity:
        raise ValueError("entity_id is required")
    return explain_entity(graph, entity, read_only_db=path, backend="auto")


def _tool_what_if(args: dict[str, Any]) -> dict[str, Any]:
    graph, path = _load_rl(args.get("target"))
    opts = {
        "revoke_decisions": [args["revoke_decision"]] if args.get("revoke_decision") else [],
        "waive_findings": [args["waive_finding"]] if args.get("waive_finding") else [],
        "pass_suites": [args["pass_suite"]] if args.get("pass_suite") else [],
        "rebuild_artifacts": [args["rebuild_artifact"]] if args.get("rebuild_artifact") else [],
    }
    before = _sha256(path)
    result = simulate_what_if(graph, read_only_db=path, backend="auto", **opts)
    after = _sha256(path)
    if before != after:  # fail loud: should be impossible
        raise RuntimeError("what_if changed the .rl file on disk; refusing to report")
    return {
        "release_id": result["release_id"],
        "backend": result["backend"],
        "mutations": result["mutations"],
        "verdict_before": result["verdict_before"],
        "verdict_after": result["verdict_after"],
        "verdict_changed": result["verdict_changed"],
        "summary_before": result["summary_before"],
        "summary_after": result["summary_after"],
        "summary_delta": result["summary_delta"],
        "rolled_back": True,
        "file_sha256_before": before,
        "file_sha256_after": after,
        "file_unchanged": before == after,
        "note": "Hypothetical only. Nothing was written; this is not a real waiver or approval.",
    }


_HANDLERS = {
    "release_check": _tool_release_check,
    "explain": _tool_explain,
    "what_if": _tool_what_if,
}


def _call_tool(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    handler = _HANDLERS.get(name)
    if handler is None:
        raise KeyError(name)
    try:
        # Keep library prints off the JSON-RPC channel.
        with contextlib.redirect_stdout(sys.stderr):
            payload = handler(params.get("arguments") or {})
        text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False, default=str)
        return {"content": [{"type": "text", "text": text}], "isError": False}
    except Exception as exc:  # tool errors are reported in-band, never as a pass
        return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}


def handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Return a JSON-RPC response for a request, or None for notifications."""
    method = msg.get("method")
    mid = msg.get("id")
    is_notification = "id" not in msg

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code: int, text: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if is_notification:
        return None
    if method == "initialize":
        return ok({
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        })
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        try:
            return ok(_call_tool(msg.get("params") or {}))
        except KeyError as exc:
            return err(-32602, f"unknown tool: {exc.args[0]}")
    return err(-32601, f"method not found: {method}")


def main() -> int:
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict):
                raise ValueError("not an object")
        except ValueError:
            resp: dict[str, Any] | None = {
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": "parse error"},
            }
        else:
            resp = handle(msg)
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
