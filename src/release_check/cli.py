"""Command-line interface for Release Check."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Sequence

from release_check.analyze import diff_releases, explain_entity
from release_check.formatters import (
    format_check_markdown,
    format_check_text,
    format_diff_markdown,
    format_what_if_markdown,
)
from release_check.graph import ReleaseGraph, extract_minimal_proof_graph
from release_check.receipt import sign_verdict_receipt, verify_verdict_receipt
from release_check.scanner import scan_git_repository, scan_release_directory
from release_check.simulate import simulate_what_if
from release_check.verdict import evaluate_release

EXIT_CODES = {
    "GO": 0,
    "HOLD": 2,
    "NO_GO": 3,
}


def _load_target(target_str: str, args: argparse.Namespace) -> tuple[ReleaseGraph, Path | None]:
    """Load a ReleaseGraph and optionally return a read-only ``.rl`` path."""
    if getattr(args, "from_git", False):
        return (
            scan_git_repository(
                target_str,
                since=getattr(args, "since", None),
                max_commits=getattr(args, "max_commits", 15),
                release_id=getattr(args, "release_id", None),
                policy_path=getattr(args, "policy", None),
                auto_adrs=not getattr(args, "no_auto_adrs", False),
                adr_dirs=getattr(args, "adr_dir", None) or (),
                sarif_paths=getattr(args, "sarif", None) or (),
                junit_specs=getattr(args, "junit", None) or (),
            ),
            None,
        )
    if getattr(args, "sarif", None):
        raise ValueError(
            "--sarif can only be ingested with --from-git; a .rl database, snapshot or "
            "release directory cannot take a SARIF report, so it would be silently ignored"
        )
    target = Path(target_str)
    if target.is_file() and target.suffix == ".rl":
        graph = ReleaseGraph.from_relate_db(
            target, release_id=getattr(args, "release_id", None)
        )
        return graph, target
    if target.is_file() and target.suffix == ".json":
        return ReleaseGraph.load_snapshot(target), None
    return scan_release_directory(target), None


def _cmd_scan(args: argparse.Namespace) -> int:
    graph, _ = _load_target(args.repo_dir, args)
    out_path = Path(args.out)
    graph.save_snapshot(out_path)
    if args.cypher_out:
        cpath = Path(args.cypher_out)
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(graph.export_cypher_seed(), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "ok",
                "release_id": graph.release_id,
                "nodes": len(graph.nodes()),
                "edges": len(graph.edges()),
                "graph_digest": graph.graph_digest(),
                "snapshot": str(out_path),
            },
            sort_keys=True,
        )
    )
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    graph, readonly_rl = _load_target(args.target, args)
    use_readonly = readonly_rl if (readonly_rl is not None and not args.db and not args.replay and args.backend != "memory") else None

    policy_doc = None
    if getattr(args, "policy", None):
        policy_doc = json.loads(Path(args.policy).read_text(encoding="utf-8"))
    if isinstance(policy_doc, dict) and policy_doc.get("strict_evidence") is True:
        release_node = graph.get_node("Release", graph.release_id)
        if release_node is not None:
            release_node.properties["strict_evidence"] = True
    # strict_evidence / sarif_supplied are read from the Release node, where the
    # scanner recorded them (auto-discovered release-policy.json included).
    policy_for_eval = policy_doc if isinstance(policy_doc, dict) else None
    report = evaluate_release(
        graph,
        db_path=args.db,
        read_only_db=use_readonly,
        backend=args.backend,
        replay=args.replay,
        policy=policy_for_eval,
    )

    if args.cypher_out:
        cpath = Path(args.cypher_out)
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(graph.export_cypher_seed(), encoding="utf-8")

    if getattr(args, "export_proof", None):
        proof_path = Path(args.export_proof)
        proof_path.parent.mkdir(parents=True, exist_ok=True)
        proof_graph, proof_meta = extract_minimal_proof_graph(graph, report)
        # Build and validate beside the target; only a proof that reproduces the
        # verdict is moved into place, a rejected one is deleted.
        # A private, uniquely named directory next to the target: this invocation
        # owns it and everything in it (sidecars included), and removes only it.
        tmp_dir = Path(tempfile.mkdtemp(prefix=".proof-", dir=proof_path.parent))
        tmp_path = tmp_dir / proof_path.name
        try:
            if proof_path.suffix.lower() == ".json":
                proof_graph.save_snapshot(tmp_path)
                proof_report = evaluate_release(
                    proof_graph, backend="memory", replay=True, policy=policy_for_eval
                )
            else:
                proof_report = evaluate_release(
                    proof_graph,
                    db_path=tmp_path,
                    backend="relate",
                    replay=False,
                    policy=policy_for_eval,
                )
            if (
                proof_report["verdict"] != report["verdict"]
                or proof_report["summary"] != report["summary"]
            ):
                raise RuntimeError(
                    "Minimal proof export parity check failed (proof file not written): "
                    f"full={report['verdict']}/{report['summary']} vs "
                    f"proof={proof_report['verdict']}/{proof_report['summary']}"
                )
            os.replace(tmp_path, proof_path)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        proof_sha = "sha256:" + hashlib.sha256(proof_path.read_bytes()).hexdigest()
        print(
            f"Proof artifact exported: {proof_path} "
            f"({proof_meta['proof_nodes']}/{proof_meta['full_nodes']} nodes, "
            f"{proof_meta['proof_edges']}/{proof_meta['full_edges']} edges, "
            f"-{proof_meta['reduction_pct']}%, verified {proof_report['verdict']} parity, "
            f"{proof_sha[:23]}...)",
            file=sys.stderr,
        )

    if args.out:
        opath = Path(args.out)
        opath.parent.mkdir(parents=True, exist_ok=True)
        opath.write_text(
            json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    receipt_key_id: str | None = None
    if args.sign:
        envelope = sign_verdict_receipt(
            report,
            key_path=args.key,
            signed_by=args.signed_by,
            signed_at="2026-12-01T00:00:00+00:00" if args.replay else None,
        )
        receipt_key_id = str(envelope["key_id"])
        spath = Path(args.sign)
        spath.parent.mkdir(parents=True, exist_ok=True)
        spath.write_text(
            json.dumps(envelope, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    fmt = getattr(args, "format", "text")
    if fmt == "json":
        print(json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False))
    elif fmt == "markdown":
        print(format_check_markdown(report, receipt_key_id=receipt_key_id), end="")
    else:
        print(format_check_text(report), end="")
    return EXIT_CODES.get(report["verdict"], 1)


def _cmd_what_if(args: argparse.Namespace) -> int:
    graph, readonly_rl = _load_target(args.target, args)
    use_readonly = readonly_rl if (readonly_rl is not None and not args.replay and args.backend != "memory") else None

    result = simulate_what_if(
        graph,
        read_only_db=use_readonly,
        backend=args.backend,
        replay=args.replay,
        revoke_decisions=args.revoke_decision or (),
        waive_findings=args.waive or (),
        pass_suites=args.pass_suite or (),
        rebuild_artifacts=args.rebuild_artifact or (),
    )

    if args.out:
        opath = Path(args.out)
        opath.parent.mkdir(parents=True, exist_ok=True)
        opath.write_text(
            json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    fmt = getattr(args, "format", "text")
    if fmt == "json":
        print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))
    elif fmt == "markdown":
        print(format_what_if_markdown(result), end="")
    else:
        arrow = f"{result['verdict_before']} -> {result['verdict_after']}"
        print(f"What-If [{result['release_id']}]: {arrow} (backend={result['backend']})")
        for mut in result["mutations"]:
            print(f"  * {mut['op']}: {mut['target']}")
        for name, delta in result["summary_delta"].items():
            if delta != 0:
                sign = "+" if delta > 0 else ""
                print(
                    f"  - {name}: {result['summary_before'][name]} -> "
                    f"{result['summary_after'][name]} ({sign}{delta})"
                )
        if not any(result["summary_delta"].values()):
            print("  (no change in hazard counts)")
    return EXIT_CODES.get(result["verdict_after"], 1)


def _cmd_explain(args: argparse.Namespace) -> int:
    graph, readonly_rl = _load_target(args.target, args)
    use_readonly = readonly_rl if (readonly_rl is not None and not args.replay and args.backend != "memory") else None

    result = explain_entity(
        graph,
        args.entity,
        read_only_db=use_readonly,
        backend=args.backend,
        replay=args.replay,
    )
    if args.out:
        opath = Path(args.out)
        opath.parent.mkdir(parents=True, exist_ok=True)
        opath.write_text(
            json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    fmt = getattr(args, "format", "text")
    if fmt == "json":
        print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))
    else:
        node = result["node"]
        print(f"Explain [{result['release_id']}] {node['label']}:{node['id']} (verdict={result['verdict']}, backend={result['backend']})")
        for note in result["causal_notes"]:
            print(f"  * {note}")
        if result["incoming"]:
            print("  Incoming edges:")
            for e in result["incoming"]:
                print(f"    <- [:{e['rel_type']}] <- {e['from_label']}:{e['from_id']}")
        if result["outgoing"]:
            print("  Outgoing edges:")
            for e in result["outgoing"]:
                print(f"    -> [:{e['rel_type']}] -> {e['to_label']}:{e['to_id']}")
        if result["related_hits"]:
            print("  Hazard involvement:")
            for cname, hits in result["related_hits"].items():
                for h in hits:
                    print(f"    - {cname}: {' -> '.join(h.get('path', []))}")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    before_graph, before_rl = _load_target(args.before, args)
    after_graph, after_rl = _load_target(args.after, args)
    use_b = before_rl if (before_rl is not None and not args.replay and args.backend != "memory") else None
    use_a = after_rl if (after_rl is not None and not args.replay and args.backend != "memory") else None

    result = diff_releases(
        before_graph,
        after_graph,
        before_rl=use_b,
        after_rl=use_a,
        backend=args.backend,
        replay=args.replay,
    )
    if args.out:
        opath = Path(args.out)
        opath.parent.mkdir(parents=True, exist_ok=True)
        opath.write_text(
            json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    fmt = getattr(args, "format", "text")
    if fmt == "json":
        print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))
    elif fmt == "markdown":
        print(format_diff_markdown(result), end="")
    else:
        print(
            f"Diff [{result['before_release_id']} -> {result['after_release_id']}]: "
            f"{result['verdict_before']} -> {result['verdict_after']} (backend={result['backend']})"
        )
        for name, delta in result["summary_delta"].items():
            if delta != 0 or result["summary_after"][name] > 0:
                sign = "+" if delta > 0 else ""
                print(
                    f"  - {name}: {result['summary_before'][name]} -> "
                    f"{result['summary_after'][name]} ({sign}{delta})"
                )
    return EXIT_CODES.get(result["verdict_after"], 1)


def _cmd_verify(args: argparse.Namespace) -> int:
    path = Path(args.receipt)
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"Attestation: invalid (could not parse JSON: {exc})")
        return 1
    anchors = list(args.trusted_key or ())
    if args.policy:
        policy = json.loads(Path(args.policy).read_text(encoding="utf-8"))
        if not isinstance(policy, dict) or "trusted_signers" not in policy:
            raise ValueError("verification policy must contain trusted_signers: [fingerprints]")
        signers = policy["trusted_signers"]
        if not isinstance(signers, list) or any(
            not isinstance(signer, str) or not re.fullmatch(r"ed25519:[0-9a-f]{16}", signer)
            for signer in signers
        ):
            raise ValueError("policy trusted_signers must be a list of ed25519 fingerprints")
        anchors.extend(signers)
    result = verify_verdict_receipt(envelope, trusted_keys=anchors)
    if result["valid"]:
        print(f"Attestation: {result['status']}")
        print(f"  Trust:     {result['reason']}")
        print(f"  Type:      {result.get('payload_type')}")
        print(f"  Signed by: {result['signed_by']}")
        print(f"  Key ID:    {result['key_id']}")
        if result.get("verdict") is not None:
            print(f"  Verdict:   {result.get('verdict')}")
        return 0 if result["trusted"] else 2
    print(f"Attestation: invalid ({result['reason']})")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release-check",
        description="Graph-native release readiness checker built on Relate by Neo4j (.rl).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def _add_git_options(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument(
            "--from-git",
            action="store_true",
            help="Scan a real Git repository (git log + live SHA-256 + Python AST symbols) instead of release-manifest.json.",
        )
        subparser.add_argument(
            "--since",
            help="Git base ref for --from-git (scans <since>..HEAD instead of the last --max-commits).",
        )
        subparser.add_argument(
            "--max-commits",
            type=int,
            default=15,
            help="Maximum recent non-merge commits to scan under --from-git when --since is unset (default: 15).",
        )
        subparser.add_argument(
            "--policy",
            help="Optional release-policy.json overlay (findings, waivers, doc claims, test suites, artifacts) for --from-git.",
        )
        subparser.add_argument(
            "--release-id",
            help="Optional release identifier override for --from-git (defaults to policy release_id or git-<HEAD>).",
        )
        subparser.add_argument(
            "--sarif",
            action="append",
            help="Import findings from a SARIF 2.1.0 JSON scan (CodeQL, Semgrep, Trivy, Bandit, Ruff; repeatable).",
        )
        subparser.add_argument(
            "--junit",
            action="append",
            help="Import test suites from JUnit XML (pytest, cargo nextest, Jest; optional path.xml::src/prefix scope; repeatable).",
        )
        subparser.add_argument(
            "--adr-dir",
            action="append",
            help="Explicit Markdown ADR directory to scan under --from-git (defaults to auto-detecting docs/adr/ etc.).",
        )
        subparser.add_argument(
            "--no-auto-adrs",
            action="store_true",
            help="Disable automatic Markdown ADR and doc-reference discovery under --from-git.",
        )

    p_scan = sub.add_parser("scan", help="Scan a release directory or Git repository into a canonical graph snapshot.")
    p_scan.add_argument("repo_dir", help="Directory containing release-manifest.json, or a Git repository with --from-git.")
    p_scan.add_argument("--out", required=True, help="Output path for the canonical graph snapshot JSON.")
    p_scan.add_argument("--cypher-out", help="Optional path to write the Cypher 25 seed script.")
    _add_git_options(p_scan)
    p_scan.set_defaults(func=_cmd_scan)

    p_check = sub.add_parser("check", help="Evaluate release readiness and compute GO / HOLD / NO_GO.")
    p_check.add_argument("target", help="Release directory, Git repository (with --from-git), or graph snapshot JSON.")
    p_check.add_argument("--db", help="Optional Relate .rl database file path.")
    p_check.add_argument(
        "--backend",
        choices=("auto", "relate", "memory"),
        default="auto",
        help="Execution backend (default: auto).",
    )
    p_check.add_argument(
        "--replay",
        action="store_true",
        help="Run deterministic offline replay (forces memory engine and fixed receipt timestamp).",
    )
    p_check.add_argument("--out", help="Optional output path for report.json.")
    p_check.add_argument("--sign", help="Optional output path for an Ed25519 signed receipt JSON.")
    p_check.add_argument("--key", help="Optional PEM path for the Ed25519 signing key.")
    p_check.add_argument("--signed-by", help="Optional signer label (defaults to ed25519 key fingerprint).")
    p_check.add_argument("--cypher-out", help="Optional path to write the Cypher 25 seed script.")
    p_check.add_argument(
        "--export-proof",
        help="Optional path (.rl or .json) to export a minimal causal proof subgraph verified for verdict parity.",
    )
    p_check.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Console output format (default: text; markdown is GitHub PR/Step Summary ready).",
    )
    _add_git_options(p_check)
    p_check.set_defaults(func=_cmd_check)

    p_verify = sub.add_parser(
        "verify",
        help="Verify receipt integrity and signer trust offline.",
        description=(
            "Verify receipt integrity and signer trust offline. Exit codes: "
            "0 = valid_trusted; 1 = invalid receipt or input error; "
            "2 = valid_untrusted (including when no trust anchor is supplied)."
        ),
    )
    p_verify.add_argument("receipt", help="Path to signed receipt JSON file.")
    p_verify.add_argument(
        "--trusted-key", action="append", metavar="FINGERPRINT-OR-PEM",
        help="Trusted ed25519 fingerprint, public PEM file path, or inline public PEM (repeatable).",
    )
    p_verify.add_argument(
        "--policy", help="Policy JSON containing trusted_signers: [fingerprints]; combined with --trusted-key.",
    )
    p_verify.set_defaults(func=_cmd_verify)

    p_whatif = sub.add_parser(
        "what-if",
        help="Run a read-only counterfactual simulation (transactional Cypher + rollback in Relate).",
    )
    p_whatif.add_argument(
        "target",
        help="Persisted Relate .rl file, release directory, Git repository (with --from-git), or graph snapshot JSON.",
    )
    p_whatif.add_argument(
        "--revoke-decision",
        action="append",
        help="Hypothetically supersede/revoke an existing Decision ID (repeatable).",
    )
    p_whatif.add_argument(
        "--waive",
        action="append",
        help="Hypothetically waive an existing Finding ID with a new active Decision (repeatable).",
    )
    p_whatif.add_argument(
        "--pass-suite",
        action="append",
        help="Hypothetically mark an existing TestSuite ID as passed (repeatable).",
    )
    p_whatif.add_argument(
        "--rebuild-artifact",
        action="append",
        help="Hypothetically refresh a drifted Artifact's input_sha256 to current file hashes (repeatable).",
    )
    p_whatif.add_argument(
        "--backend",
        choices=("auto", "relate", "memory"),
        default="auto",
        help="Execution backend (default: auto).",
    )
    p_whatif.add_argument(
        "--replay",
        action="store_true",
        help="Run deterministic pure-Python simulation.",
    )
    p_whatif.add_argument("--out", help="Optional output path for the what-if JSON diff.")
    p_whatif.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Console output format (default: text).",
    )
    _add_git_options(p_whatif)
    p_whatif.set_defaults(func=_cmd_what_if)

    p_explain = sub.add_parser(
        "explain",
        help="Inspect an entity's multi-hop neighborhood, causal lineage, and hazard involvement.",
    )
    p_explain.add_argument(
        "target",
        help="Persisted Relate .rl file, release directory, Git repository (with --from-git), or graph snapshot JSON.",
    )
    p_explain.add_argument(
        "entity",
        help="Entity ID (e.g. F-01, D-01, src/crypto/signer.py) or Label:id.",
    )
    p_explain.add_argument(
        "--backend",
        choices=("auto", "relate", "memory"),
        default="auto",
        help="Execution backend (default: auto).",
    )
    p_explain.add_argument("--replay", action="store_true", help="Run deterministic pure-Python explanation.")
    p_explain.add_argument("--out", help="Optional output path for the explain JSON.")
    p_explain.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Console output format (default: text).",
    )
    _add_git_options(p_explain)
    p_explain.set_defaults(func=_cmd_explain)

    p_diff = sub.add_parser(
        "diff",
        help="Compare two releases (.rl databases, release directories, or snapshots) and show resolved/new hazards.",
    )
    p_diff.add_argument("before", help="Baseline release (.rl file, release directory, or snapshot JSON).")
    p_diff.add_argument("after", help="Candidate release (.rl file, release directory, or snapshot JSON).")
    p_diff.add_argument(
        "--backend",
        choices=("auto", "relate", "memory"),
        default="auto",
        help="Execution backend (default: auto).",
    )
    p_diff.add_argument("--replay", action="store_true", help="Run deterministic pure-Python diff.")
    p_diff.add_argument("--out", help="Optional output path for the diff JSON.")
    p_diff.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Console output format (default: text).",
    )
    p_diff.set_defaults(func=_cmd_diff)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (RuntimeError, FileNotFoundError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
