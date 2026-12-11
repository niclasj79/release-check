"""End-to-end test suite for standalone Release Check (Relate by Neo4j)."""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from release_check.cli import main
from release_check.graph import QUERY_ORDER, ReleaseGraph, RelateGraphStore, load_query_manifest
from release_check.receipt import sign_verdict_receipt, verify_verdict_receipt
from release_check.scanner import scan_git_repository, scan_release_directory
from release_check.verdict import REPORT_SCHEMA, evaluate_release

PKG_ROOT = Path(__file__).resolve().parents[1]
FAILING_FIXTURE = PKG_ROOT / "fixture_repo" / "failing_release"
HOLD_FIXTURE = PKG_ROOT / "fixture_repo" / "hold_release"
CLEAN_FIXTURE = PKG_ROOT / "fixture_repo" / "clean_release"


def test_failing_release_triggers_all_five_checks_and_no_go() -> None:
    graph = scan_release_directory(FAILING_FIXTURE)
    report = evaluate_release(graph, replay=True)

    assert report["schema"] == REPORT_SCHEMA
    assert report["release_id"] == "rel-2.4.0-rc1"
    assert report["version"] == "2.4.0-rc1"
    assert report["backend"] == "memory"
    assert report["replay"] is True
    assert report["verdict"] == "NO_GO"
    assert report["graph_digest"].startswith("sha256:")

    assert report["summary"] == {
        "unwaived_blockers": 2,
        "artifact_provenance_drift": 1,
        "stale_doc_claims": 1,
        "superseded_references": 1,
        "untested_risk_surface": 1,
    }
    assert report["blast_radius"] == {
        "commits": 2,
        "files": 3,
        "symbols": 5,
        "doc_claims": 3,
        "test_suites": 2,
        "findings": 3,
        "decisions": 3,
        "artifacts": 1,
    }

    # Multi-hop waiver logic:
    # - F-01 was waived by D-01, which was superseded by D-02 -> MUST surface
    # - F-02 has no waiver -> MUST surface
    # - F-03 is actively waived by unsuperseded D-03 -> MUST NOT surface
    blocker_ids = {h["finding_id"] for h in report["checks"]["unwaived_blockers"]["hits"]}
    assert blocker_ids == {"F-01", "F-02"}

    # Every hit carries a multi-hop graph path
    for check_name, check_data in report["checks"].items():
        assert check_data["count"] == len(check_data["hits"]), check_name
        for hit in check_data["hits"]:
            assert isinstance(hit.get("path"), list) and len(hit["path"]) >= 3

    # Exact artifact drift on signer.py only (rate_limit.py used @live)
    drift_files = [h["file_path"] for h in report["checks"]["artifact_provenance_drift"]["hits"]]
    assert drift_files == ["src/crypto/signer.py"]

    # Stale doc claim DC-01 only (DC-03 was freshly verified at @live)
    stale_ids = [h["claim_id"] for h in report["checks"]["stale_doc_claims"]["hits"]]
    assert stale_ids == ["DC-01"]

    # Superseded decision reference DC-02 -> D-01 superseded by D-02
    sup_hits = report["checks"]["superseded_references"]["hits"]
    assert len(sup_hits) == 1
    assert sup_hits[0]["claim_id"] == "DC-02"
    assert sup_hits[0]["superseded_decision_id"] == "D-01"
    assert sup_hits[0]["superseding_decision_id"] == "D-02"

    # Untested high-risk surface: ledger.py (TS-payments passes but covers only settlement_client.py)
    untested = [h["file_path"] for h in report["checks"]["untested_risk_surface"]["hits"]]
    assert untested == ["src/payments/ledger.py"]

    # All 6 Cypher queries manifest entries match bundled queries/ and embed Cypher text
    manifest = load_query_manifest()
    assert [q["name"] for q in report["cypher_queries"]] == list(QUERY_ORDER)
    assert report["cypher_queries"] == manifest
    for q in report["cypher_queries"]:
        assert "MATCH" in q["cypher"] and "RETURN" in q["cypher"]


def test_clean_release_verdict_is_go_and_live_file_edit_triggers_drift(tmp_path: Path) -> None:
    report = evaluate_release(scan_release_directory(CLEAN_FIXTURE), replay=True)
    assert report["verdict"] == "GO"
    assert all(count == 0 for count in report["summary"].values())

    # Copy clean fixture, freeze real SHA into manifest, then edit signer.py on disk -> drift!
    mutated = tmp_path / "drifted_release"
    shutil.copytree(CLEAN_FIXTURE, mutated)
    baseline_graph = scan_release_directory(mutated)
    signer_sha = baseline_graph.get_node("File", "src/crypto/signer.py").properties["sha256"]

    manifest_path = mutated / "release-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for dep in manifest["artifacts"][0]["derived_from"]:
        if dep["file"] == "src/crypto/signer.py":
            dep["input_sha256"] = signer_sha
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Before edit: still GO
    assert evaluate_release(scan_release_directory(mutated), replay=True)["verdict"] == "GO"

    # Mutate 1 line in signer.py without rebuilding artifact -> live SHA diverges -> NO_GO!
    signer_file = mutated / "src" / "crypto" / "signer.py"
    signer_file.write_text(signer_file.read_text(encoding="utf-8") + "\n# post-build hotfix\n", encoding="utf-8")

    after = evaluate_release(scan_release_directory(mutated), replay=True)
    assert after["verdict"] == "NO_GO"
    assert after["summary"]["artifact_provenance_drift"] == 1
    assert after["checks"]["artifact_provenance_drift"]["hits"][0]["file_path"] == "src/crypto/signer.py"


def test_hold_release_returns_hold_and_cli_exit_code_2(tmp_path: Path) -> None:
    hold_dir = tmp_path / "hold_release"
    shutil.copytree(CLEAN_FIXTURE, hold_dir)
    manifest_path = hold_dir / "release-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    # Introduce a HOLD-only condition: stale doc claim + superseded decision reference, zero blockers/drift
    manifest["doc_claims"][0]["verified_at"] = "2026-11-01T00:00:00Z"
    manifest["doc_claims"][0]["references_decisions"] = ["D-01"]
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    out_report = tmp_path / "hold-report.json"
    rc = main(["check", str(hold_dir), "--replay", "--out", str(out_report)])
    assert rc == 2
    report = json.loads(out_report.read_text(encoding="utf-8"))
    assert report["verdict"] == "HOLD"
    assert report["summary"]["unwaived_blockers"] == 0
    assert report["summary"]["artifact_provenance_drift"] == 0
    assert report["summary"]["stale_doc_claims"] == 1
    assert report["summary"]["superseded_references"] == 1


def test_cli_exit_codes_and_deterministic_replay(tmp_path: Path) -> None:
    key_path = tmp_path / "signing.pem"
    r1 = tmp_path / "r1.json"
    r2 = tmp_path / "r2.json"
    s1 = tmp_path / "s1.json"
    s2 = tmp_path / "s2.json"

    rc1 = main([
        "check",
        str(FAILING_FIXTURE),
        "--replay",
        "--out",
        str(r1),
        "--sign",
        str(s1),
        "--key",
        str(key_path),
    ])
    rc2 = main([
        "check",
        str(FAILING_FIXTURE),
        "--replay",
        "--out",
        str(r2),
        "--sign",
        str(s2),
        "--key",
        str(key_path),
    ])
    assert rc1 == 3
    assert rc2 == 3
    assert r1.read_bytes() == r2.read_bytes()
    assert s1.read_bytes() == s2.read_bytes()

    # Clean fixture exits 0
    rc_clean = main(["check", str(CLEAN_FIXTURE), "--replay"])
    assert rc_clean == 0


def test_scan_snapshot_roundtrip_and_cypher_seed_export(tmp_path: Path) -> None:
    snap = tmp_path / "snapshot.json"
    cypher = tmp_path / "seed.cypher"
    assert main(["scan", str(FAILING_FIXTURE), "--out", str(snap), "--cypher-out", str(cypher)]) == 0

    seed_text = cypher.read_text(encoding="utf-8")
    assert "MATCH (n) DETACH DELETE n;" in seed_text
    assert "CREATE (:Release " in seed_text
    assert "-[:SUPERSEDES]->(b);" in seed_text
    assert "-[:WAIVES]->(b);" in seed_text
    assert "-[:DERIVES_FROM {input_sha256:" in seed_text

    # Checking the saved snapshot produces the exact same report digest as scanning live
    from_dir = evaluate_release(scan_release_directory(FAILING_FIXTURE), replay=True)
    from_snap = evaluate_release(ReleaseGraph.load_snapshot(snap), replay=True)
    assert from_dir == from_snap

    out_from_snap = tmp_path / "from-snap.json"
    assert main(["check", str(snap), "--replay", "--out", str(out_from_snap)]) == 3
    assert json.loads(out_from_snap.read_text(encoding="utf-8")) == from_dir


def test_receipt_sign_verify_and_tamper_rejection(tmp_path: Path) -> None:
    report = evaluate_release(scan_release_directory(FAILING_FIXTURE), replay=True)
    envelope = sign_verdict_receipt(report, signed_at="2026-12-01T00:00:00+00:00")

    valid_path = tmp_path / "receipt.json"
    valid_path.write_text(json.dumps(envelope, sort_keys=True, indent=2), encoding="utf-8")
    assert verify_verdict_receipt(envelope)["valid"] is True
    # Three-state contract: signature validity is not signer identity.
    assert verify_verdict_receipt(envelope)["status"] == "valid_untrusted"
    assert main(["verify", str(valid_path)]) == 2  # no trust anchor -> valid_untrusted
    assert main(["verify", str(valid_path), "--trusted-key", envelope["signed_by"]]) == 0

    # Tamper 1: flip verdict NO_GO -> GO inside payload
    tampered_payload = json.loads(valid_path.read_text(encoding="utf-8"))
    tampered_payload["payload"]["verdict"] = "GO"
    bad_payload_path = tmp_path / "bad_payload.json"
    bad_payload_path.write_text(json.dumps(tampered_payload), encoding="utf-8")
    res_payload = verify_verdict_receipt(tampered_payload)
    assert res_payload["valid"] is False
    assert "hash mismatch" in res_payload["reason"]
    assert main(["verify", str(bad_payload_path)]) == 1

    # Tamper 2: forge key fingerprint in signed_by
    tampered_signer = json.loads(valid_path.read_text(encoding="utf-8"))
    tampered_signer["signed_by"] = "ed25519:0000000000000000"
    res_signer = verify_verdict_receipt(tampered_signer)
    assert res_signer["valid"] is False

    # Tamper 3: corrupt signature byte
    tampered_sig = json.loads(valid_path.read_text(encoding="utf-8"))
    sig = tampered_sig["signature"]
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    tampered_sig["signature"] = flipped
    res_sig = verify_verdict_receipt(tampered_sig)
    assert res_sig["valid"] is False


def test_zero_private_repo_imports_boundary() -> None:
    """Standalone Apache-2.0 invariant: zero imports from private tp_vrg."""
    checked = 0
    for py_file in list((PKG_ROOT / "src").rglob("*.py")) + list((PKG_ROOT / "tests").rglob("*.py")):
        checked += 1
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("tp_vrg"), f"forbidden import in {py_file}: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith("tp_vrg"), f"forbidden import-from in {py_file}: {mod}"
    assert checked >= 7


def test_explicit_relate_backend_errors_clearly_when_uninstalled() -> None:
    """Requesting --backend relate without relate-db or relate CLI fails loudly."""
    graph = scan_release_directory(CLEAN_FIXTURE)
    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
        pytest.skip("relate-db is installed in this environment")
    except ImportError:
        pass
    if shutil.which("relate") is not None:
        pytest.skip("relate CLI is installed in this environment")
    with pytest.raises(RuntimeError, match="Relate backend requested"):
        RelateGraphStore(graph, backend="relate")


def test_relate_sdk_backend_matches_memory_backend_parity_and_persists_rl(tmp_path: Path) -> None:
    """Native relate-db 1.5.0 execution matches memory evaluator exactly and persists .rl."""
    relate = pytest.importorskip("relate")

    # Build a synthetic HOLD fixture alongside failing and clean fixtures
    hold_dir = tmp_path / "hold_release"
    shutil.copytree(CLEAN_FIXTURE, hold_dir)
    manifest_path = hold_dir / "release-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["doc_claims"][0]["verified_at"] = "2026-11-01T00:00:00Z"
    manifest["doc_claims"][0]["references_decisions"] = ["D-01"]
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    cases = [
        ("failing", FAILING_FIXTURE, "NO_GO", 3),
        ("hold", hold_dir, "HOLD", 2),
        ("clean", CLEAN_FIXTURE, "GO", 0),
    ]
    for label, fixture_path, expected_verdict, expected_rc in cases:
        rl_path = tmp_path / f"{label}.rl"
        out_relate = tmp_path / f"report-{label}-relate.json"
        out_mem = tmp_path / f"report-{label}-mem.json"

        rc_rel = main([
            "check",
            str(fixture_path),
            "--backend",
            "relate",
            "--db",
            str(rl_path),
            "--out",
            str(out_relate),
        ])
        rc_mem = main([
            "check",
            str(fixture_path),
            "--backend",
            "memory",
            "--out",
            str(out_mem),
        ])
        assert rc_rel == expected_rc
        assert rc_mem == expected_rc
        assert rl_path.is_file() and rl_path.stat().st_size > 0

        rep_rel = json.loads(out_relate.read_text(encoding="utf-8"))
        rep_mem = json.loads(out_mem.read_text(encoding="utf-8"))
        assert rep_rel["backend"] == "relate-sdk"
        assert rep_mem["backend"] == "memory"
        assert rep_rel["verdict"] == expected_verdict

        # Exact parity on every field except backend name
        comparable_rel = {k: v for k, v in rep_rel.items() if k != "backend"}
        comparable_mem = {k: v for k, v in rep_mem.items() if k != "backend"}
        assert comparable_rel == comparable_mem, f"Relate vs memory mismatch on {label}"

        # Persisted .rl database reopens read-only with the exact node count
        conn = relate.connect(str(rl_path), read_only=True)
        try:
            rows = conn.execute("MATCH (n) RETURN count(n) AS n").data()
            expected_nodes = len(scan_release_directory(fixture_path).nodes())
            assert rows == [{"n": expected_nodes}]
        finally:
            conn.close()

        # Re-seeding the same .rl path is idempotent (no duplicate nodes/edges)
        rc_reseed = main(["check", str(fixture_path), "--backend", "relate", "--db", str(rl_path)])
        assert rc_reseed == expected_rc
        conn2 = relate.connect(str(rl_path), read_only=True)
        try:
            assert conn2.execute("MATCH (n) RETURN count(n) AS n").data() == [{"n": expected_nodes}]
        finally:
            conn2.close()


def test_signed_receipt_cross_verifies_in_browser_verify_html(tmp_path: Path) -> None:
    """With Node and a verify.html, the page validates Release Check receipts.

    Point RELEASE_CHECK_VERIFY_HTML at the verify.html to check against; this
    repo does not vendor one, so without it the test skips.
    """
    verify_html = Path(os.environ.get("RELEASE_CHECK_VERIFY_HTML", ""))
    node_bin = shutil.which("node")
    if not os.environ.get("RELEASE_CHECK_VERIFY_HTML") or not verify_html.is_file() or node_bin is None:
        pytest.skip("set RELEASE_CHECK_VERIFY_HTML to a verify.html, and install node")

    report = evaluate_release(scan_release_directory(FAILING_FIXTURE), replay=True)
    envelope = sign_verdict_receipt(report, signed_at="2026-12-01T00:00:00+00:00")
    tampered = json.loads(json.dumps(envelope))
    tampered["payload"]["verdict"] = "GO"

    html = verify_html.read_text(encoding="utf-8")
    start = html.index("<script>\n", html.index("</style>")) + len("<script>\n")
    script = html[start : html.index("</script>", start)]
    shim = (
        "const { webcrypto } = require('crypto');\n"
        "globalThis.crypto = webcrypto;\n"
        "globalThis.atob = (b) => Buffer.from(b, 'base64').toString('binary');\n"
        "globalThis.document = { getElementById: () => ({ addEventListener(){}, "
        "classList:{add(){},remove(){}}, append(){}, appendChild(){}, "
        "scrollIntoView(){}, set innerHTML(_v){}, set textContent(_v){} }) };\n"
    )
    (tmp_path / "verifier.js").write_text(shim + script, encoding="utf-8")
    driver = tmp_path / "run.js"
    driver.write_text(
        "const v = require('./verifier.js');\n"
        "const fs = require('fs');\n"
        "const cases = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));\n"
        "(async () => {\n"
        "  const out = {};\n"
        "  for (const [k, text] of Object.entries(cases)) {\n"
        "    const r = await v.verifyEnvelopeText(text);\n"
        "    out[k] = { valid: r.valid, reason: r.reason };\n"
        "  }\n"
        "  process.stdout.write(JSON.stringify(out));\n"
        "})();\n",
        encoding="utf-8",
    )
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(
        json.dumps(
            {
                "valid_receipt": json.dumps(envelope, sort_keys=True, ensure_ascii=False),
                "tampered_receipt": json.dumps(tampered, sort_keys=True, ensure_ascii=False),
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [node_bin, str(driver), str(cases_path)],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    results = json.loads(proc.stdout)
    assert results["valid_receipt"]["valid"] is True, results["valid_receipt"]
    assert results["tampered_receipt"]["valid"] is False, results["tampered_receipt"]


def test_scan_git_repository_with_real_commits_symbols_and_policy_overlay(tmp_path: Path) -> None:
    """Real --from-git scan reads git log, live SHA-256, Python AST symbols, and policy overlays."""
    repo = tmp_path / "sample_git_repo"
    (repo / "src" / "auth").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)
    (repo / "src" / "auth" / "guard.py").write_text(
        "def verify_token(tok: str) -> bool:\n    return bool(tok)\n\nclass Guard:\n    pass\n",
        encoding="utf-8",
    )
    (repo / "docs" / "security.md").write_text("# Security\nTokens are verified.\n", encoding="utf-8")

    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.com",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.com",
        }
    )
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "Add token guard"], cwd=repo, check=True, capture_output=True, env=env)

    # Bare --from-git scan without policy flags untested high-risk src/ file as HOLD
    graph = scan_git_repository(repo)
    assert graph.release_id.startswith("git-")
    assert len(graph.nodes("Commit")) == 1
    sym_names = {n.properties["name"] for n in graph.nodes("Symbol")}
    assert {"verify_token", "Guard"}.issubset(sym_names)
    file_node = graph.get_node("File", "src/auth/guard.py")
    assert file_node is not None and file_node.properties["sha256"].startswith("sha256:")
    assert file_node.properties["risk_tier"] == "high"

    bare_out = tmp_path / "bare.json"
    # No JUnit attached: still HOLD (could not verify is not a pass); state is UNKNOWN.
    assert main(["check", str(repo), "--from-git", "--replay", "--out", str(bare_out)]) == 2
    bare_rep = json.loads(bare_out.read_text(encoding="utf-8"))
    assert bare_rep["verdict"] == "HOLD"
    assert bare_rep["summary"]["untested_risk_surface"] == 1
    assert bare_rep["evidence_states"]["untested_risk_surface"] == "UNKNOWN"
    assert "untested_risk_surface" in bare_rep["not_checked"]

    # Policy overlay adding a passing test suite clears HOLD -> GO
    policy_path = tmp_path / "policy-go.json"
    policy_path.write_text(
        json.dumps(
            {
                "release_id": "rel-git-1.0.0",
                "version": "1.0.0",
                "test_suites": [
                    {
                        "id": "TS-guard",
                        "name": "Auth Guard Unit Suite",
                        "status": "passed",
                        "covers": ["src/auth/guard.py"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    go_out = tmp_path / "go.json"
    assert (
        main(["check", str(repo), "--from-git", "--policy", str(policy_path), "--replay", "--out", str(go_out)])
        == 0
    )
    assert json.loads(go_out.read_text(encoding="utf-8"))["verdict"] == "GO"

    # Policy overlay with a critical finding whose waiver was superseded -> NO_GO (exit 3)
    nogo_policy = tmp_path / "policy-nogo.json"
    nogo_policy.write_text(
        json.dumps(
            {
                "release_id": "rel-git-1.0.1",
                "test_suites": [
                    {"id": "TS-guard", "name": "Auth Guard Unit Suite", "status": "passed", "covers": ["src/auth/guard.py"]}
                ],
                "findings": [
                    {
                        "id": "F-10",
                        "severity": "critical",
                        "title": "Empty token bypass",
                        "target_file": "src/auth/guard.py",
                        "target_symbol": "verify_token",
                    }
                ],
                "decisions": [
                    {"id": "D-10", "title": "Temporary waiver", "decided_at": "2026-11-01T00:00:00Z", "waives_findings": ["F-10"], "supersedes": []},
                    {"id": "D-11", "title": "Revoke waiver", "decided_at": "2026-12-01T00:00:00Z", "waives_findings": [], "supersedes": ["D-10"]},
                ],
            }
        ),
        encoding="utf-8",
    )
    nogo_out = tmp_path / "nogo.json"
    assert (
        main(["check", str(repo), "--from-git", "--policy", str(nogo_policy), "--replay", "--out", str(nogo_out)])
        == 3
    )
    nogo_rep = json.loads(nogo_out.read_text(encoding="utf-8"))
    assert nogo_rep["verdict"] == "NO_GO"
    assert nogo_rep["summary"]["unwaived_blockers"] == 1


def test_scan_git_repository_fails_loud_on_invalid_inputs(tmp_path: Path) -> None:
    """--from-git fails loudly on non-git directories and missing policy files."""
    with pytest.raises(RuntimeError, match="not a valid git repository"):
        scan_git_repository(tmp_path)

    with pytest.raises(FileNotFoundError, match="policy overlay file not found"):
        scan_git_repository(PKG_ROOT, policy_path=tmp_path / "missing-policy.json")


def test_committed_demo_rl_databases_open_and_query_cleanly() -> None:
    """Committed inspectable demo/*.rl databases exist and answer Cypher 25 directly."""
    failing_rl = PKG_ROOT / "demo" / "failing_release.rl"
    clean_rl = PKG_ROOT / "demo" / "clean_release.rl"
    assert failing_rl.is_file() and failing_rl.stat().st_size > 0
    assert clean_rl.is_file() and clean_rl.stat().st_size > 0

    relate = pytest.importorskip("relate")
    q_blockers = (PKG_ROOT / "queries" / "unwaived_blockers.cypher").read_text(encoding="utf-8")

    conn_f = relate.connect(str(failing_rl), read_only=True)
    try:
        rows = conn_f.execute(q_blockers, {"release_id": "rel-2.4.0-rc1"}).data()
        assert {r["finding_id"] for r in rows} == {"F-01", "F-02"}
    finally:
        conn_f.close()

    conn_c = relate.connect(str(clean_rl), read_only=True)
    try:
        rows = conn_c.execute(q_blockers, {"release_id": "rel-2.4.0"}).data()
        assert rows == []
    finally:
        conn_c.close()


def test_multi_target_doc_claim_live_sha_and_static_asset_risk_tier(tmp_path: Path) -> None:
    """Multi-target DocClaim @live binds per target; static image assets stay low-risk."""
    repo = tmp_path / "dogfood_regression_repo"
    (repo / "src" / "auth").mkdir(parents=True)
    (repo / "site").mkdir(parents=True)
    (repo / "src" / "auth" / "a.py").write_text("def alpha() -> int:\n    return 1\n", encoding="utf-8")
    (repo / "src" / "auth" / "b.py").write_text("def beta() -> int:\n    return 2\n", encoding="utf-8")
    (repo / "site" / "receipt-valid.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")

    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.com",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.com",
        }
    )
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "Add auth modules and receipt png"], cwd=repo, check=True, capture_output=True, env=env)

    policy_path = tmp_path / "policy.json"
    policy_path.write_text(
        json.dumps(
            {
                "release_id": "rel-multi-1.0",
                "test_suites": [
                    {"id": "TS-1", "name": "Auth", "status": "passed", "covers": ["src/auth/a.py", "src/auth/b.py"]}
                ],
                "doc_claims": [
                    {
                        "id": "DC-MULTI",
                        "doc_path": "docs/auth.md",
                        "claim_text": "Both auth modules verified together",
                        "verified_at": "2099-01-01T00:00:00Z",
                        "source_sha": "@live",
                        "targets": ["src/auth/a.py", "src/auth/b.py"],
                        "references_decisions": [],
                        "superseded_by": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    graph = scan_git_repository(repo, policy_path=policy_path)
    png_node = graph.get_node("File", "site/receipt-valid.png")
    assert png_node is not None and png_node.properties["risk_tier"] == "low"

    mem_rep = evaluate_release(graph, backend="memory")
    assert mem_rep["verdict"] == "GO"
    assert mem_rep["summary"]["stale_doc_claims"] == 0
    assert mem_rep["summary"]["untested_risk_surface"] == 0

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    rel_rep = evaluate_release(graph, backend="relate")
    assert rel_rep["verdict"] == "GO"
    assert {k: v for k, v in rel_rep.items() if k != "backend"} == {
        k: v for k, v in mem_rep.items() if k != "backend"
    }


def test_direct_rl_evaluation_is_readonly_and_matches_source_scan(tmp_path: Path) -> None:
    """release-check check <file.rl> evaluates read-only with identical digest and zero disk mutation."""
    pytest.importorskip("relate")
    import hashlib

    rl_copy = tmp_path / "failing.rl"
    shutil.copy2(PKG_ROOT / "demo" / "failing_release.rl", rl_copy)
    before_bytes = hashlib.sha256(rl_copy.read_bytes()).hexdigest()

    out_rl = tmp_path / "from-rl.json"
    rc = main(["check", str(rl_copy), "--out", str(out_rl)])
    assert rc == 3
    after_bytes = hashlib.sha256(rl_copy.read_bytes()).hexdigest()
    assert before_bytes == after_bytes, "read-only .rl evaluation must not modify file bytes on disk"

    rep_rl = json.loads(out_rl.read_text(encoding="utf-8"))
    rep_src = evaluate_release(scan_release_directory(FAILING_FIXTURE), backend="relate")
    assert rep_rl == rep_src


def test_transitive_three_hop_supersession_chain_parity() -> None:
    """Report direct replacement D-2 and retain D-3 as chain context on both backends."""
    g = ReleaseGraph("rel-chain-1", "1.0.0")
    g.add_node("Release", "rel-chain-1", version="1.0.0", created_at="2026-12-01T00:00:00Z")
    g.add_node("Decision", "D-1", title="Original policy", decided_at="2026-01-01T00:00:00Z")
    g.add_node("Decision", "D-2", title="Interim update", decided_at="2026-06-01T00:00:00Z")
    g.add_node("Decision", "D-3", title="Final governing policy", decided_at="2026-11-01T00:00:00Z")
    g.add_node("DocClaim", "DC-1", doc_path="docs/policy.md", claim_text="Cites D-1", verified_at="2026-12-01T00:00:00Z", source_sha="")
    g.add_edge("REFERENCES", "DocClaim", "DC-1", "Decision", "D-1")
    g.add_edge("SUPERSEDES", "Decision", "D-2", "Decision", "D-1")
    g.add_edge("SUPERSEDES", "Decision", "D-3", "Decision", "D-2")

    mem_rep = evaluate_release(g, backend="memory")
    assert mem_rep["verdict"] == "HOLD"
    hits = mem_rep["checks"]["superseded_references"]["hits"]
    assert len(hits) == 1
    assert hits[0]["superseded_decision_id"] == "D-1"
    assert hits[0]["superseding_decision_id"] == "D-2"
    assert hits[0]["path"] == ["DocClaim:DC-1", "Decision:D-1", "Decision:D-2"]
    assert hits[0]["context_chains"] == [["D-1", "D-2", "D-3"]]

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    rel_rep = evaluate_release(g, backend="relate")
    assert {k: v for k, v in rel_rep.items() if k != "backend"} == {
        k: v for k, v in mem_rep.items() if k != "backend"
    }


def test_what_if_revoke_decision_flips_clean_release_go_to_no_go_and_matches_parity(tmp_path: Path) -> None:
    """Revoking active waiver D-03 flips clean_release GO -> NO_GO without touching disk .rl."""
    from release_check.simulate import simulate_what_if

    g = scan_release_directory(CLEAN_FIXTURE)
    mem_sim = simulate_what_if(g, backend="memory", revoke_decisions=["D-03"])
    assert mem_sim["verdict_before"] == "GO"
    assert mem_sim["verdict_after"] == "NO_GO"
    assert mem_sim["verdict_changed"] is True
    assert mem_sim["summary_delta"]["unwaived_blockers"] == 1
    assert mem_sim["summary_delta"]["superseded_references"] == 1
    introduced_fids = {h["finding_id"] for h in mem_sim["introduced_hits"]["unwaived_blockers"]}
    assert introduced_fids == {"F-03"}

    # Fail-loud on empty or invalid mutation targets
    with pytest.raises(ValueError, match="requires at least one mutation"):
        simulate_what_if(g, backend="memory")
    with pytest.raises(ValueError, match="Decision 'D-999' not found"):
        simulate_what_if(g, backend="memory", revoke_decisions=["D-999"])

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    import hashlib

    rl_copy = tmp_path / "clean.rl"
    shutil.copy2(PKG_ROOT / "demo" / "clean_release.rl", rl_copy)
    before_sha = hashlib.sha256(rl_copy.read_bytes()).hexdigest()

    out_json = tmp_path / "whatif-clean.json"
    rc = main(["what-if", str(rl_copy), "--revoke-decision", "D-03", "--out", str(out_json)])
    assert rc == 3
    assert hashlib.sha256(rl_copy.read_bytes()).hexdigest() == before_sha

    rel_sim = json.loads(out_json.read_text(encoding="utf-8"))
    assert rel_sim["backend"] == "relate-sdk"
    for field in ("verdict_before", "verdict_after", "summary_before", "summary_after", "summary_delta", "resolved_hits", "introduced_hits"):
        assert rel_sim[field] == mem_sim[field], f"what-if parity mismatch on {field}"


def test_what_if_remediation_moves_failing_release_no_go_to_hold(tmp_path: Path) -> None:
    """Waiving F-01/F-02 and rebuilding the drifted wheel resolves NO_GO -> HOLD (all suites already pass)."""
    out_json = tmp_path / "whatif-failing.json"
    rc = main([
        "what-if",
        str(FAILING_FIXTURE),
        "--waive",
        "F-01",
        "--waive",
        "F-02",
        "--rebuild-artifact",
        "ART-wheel-2.4.0-rc1",
        "--out",
        str(out_json),
    ])
    assert rc == 2
    res = json.loads(out_json.read_text(encoding="utf-8"))
    assert res["verdict_before"] == "NO_GO"
    assert res["verdict_after"] == "HOLD"
    assert res["summary_after"]["unwaived_blockers"] == 0
    assert res["summary_after"]["artifact_provenance_drift"] == 0
    # ledger.py stays untested: the payments suite passes but does not cover it
    assert res["summary_after"]["untested_risk_surface"] == 1
    assert res["summary_after"]["stale_doc_claims"] == 1
    assert res["summary_after"]["superseded_references"] == 1


def test_explain_entity_traces_revoked_waiver_and_matches_relate_parity(tmp_path: Path) -> None:
    """release-check explain traces F-01's revoked waiver (D-01 -> D-02) with exact backend parity."""
    from release_check.analyze import explain_entity

    g = scan_release_directory(FAILING_FIXTURE)
    mem_exp = explain_entity(g, "F-01", backend="memory")
    assert mem_exp["node"]["label"] == "Finding"
    assert mem_exp["node"]["id"] == "F-01"
    assert any("D-01" in n and "D-02" in n and "revoked" in n for n in mem_exp["causal_notes"])
    assert "unwaived_blockers" in mem_exp["related_hits"]

    with pytest.raises(ValueError, match="not found"):
        explain_entity(g, "NO-SUCH-ID", backend="memory")

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    out_json = tmp_path / "explain-f01.json"
    rc = main(["explain", str(PKG_ROOT / "demo" / "failing_release.rl"), "F-01", "--out", str(out_json)])
    assert rc == 0
    rel_exp = json.loads(out_json.read_text(encoding="utf-8"))
    assert rel_exp["backend"] == "relate-sdk"
    for key in ("node", "incoming", "outgoing", "causal_notes", "related_hits"):
        assert rel_exp[key] == mem_exp[key], f"explain parity mismatch on {key}"


def test_diff_releases_tracks_resolved_hazards_between_failing_and_clean(tmp_path: Path) -> None:
    """release-check diff compares failing vs clean releases and classifies all 5 resolved checks."""
    out_json = tmp_path / "diff.json"
    rc = main(["diff", str(FAILING_FIXTURE), str(CLEAN_FIXTURE), "--replay", "--out", str(out_json)])
    assert rc == 0
    diff = json.loads(out_json.read_text(encoding="utf-8"))
    assert diff["verdict_before"] == "NO_GO"
    assert diff["verdict_after"] == "GO"
    assert diff["verdict_changed"] is True
    assert diff["introduced"] == {}
    assert diff["persisting"] == {}
    assert set(diff["resolved"]) == {
        "unwaived_blockers",
        "artifact_provenance_drift",
        "stale_doc_claims",
        "superseded_references",
        "untested_risk_surface",
    }

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    out_rl = tmp_path / "diff-rl.json"
    rc_rl = main([
        "diff",
        str(PKG_ROOT / "demo" / "failing_release.rl"),
        str(PKG_ROOT / "demo" / "clean_release.rl"),
        "--out",
        str(out_rl),
    ])
    assert rc_rl == 0
    diff_rl = json.loads(out_rl.read_text(encoding="utf-8"))
    assert diff_rl["backend"] == "relate-sdk"
    assert {k: v for k, v in diff_rl.items() if k != "backend"} == {
        k: v for k, v in diff.items() if k != "backend"
    }


def test_markdown_and_json_cli_formats_and_self_check_policy(capsys: pytest.CaptureFixture[str]) -> None:
    """--format markdown emits GitHub PR tables + paths; self-check policy passes GO on this repo."""
    rc = main(["check", str(FAILING_FIXTURE), "--replay", "--format", "markdown"])
    assert rc == 3
    md = capsys.readouterr().out
    assert "## Release Check:" in md
    assert "| `unwaived_blockers` | `NO_GO` |" in md
    assert "Release:rel-2.4.0-rc1 -> Commit:c-101 -> File:src/auth/rate_limit.py -> Finding:F-01" in md

    rc_json = main(["diff", str(FAILING_FIXTURE), str(CLEAN_FIXTURE), "--replay", "--format", "json"])
    assert rc_json == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["schema"] == "release-check-diff/1"
    assert parsed["verdict_before"] == "NO_GO" and parsed["verdict_after"] == "GO"

    # Self-check this repository itself using examples/self-check-policy.json
    self_policy = PKG_ROOT / "examples" / "self-check-policy.json"
    assert self_policy.is_file()
    rc_self = main([
        "check",
        str(PKG_ROOT),
        "--from-git",
        "--policy",
        str(self_policy),
        "--replay",
        "--format",
        "markdown",
    ])
    self_md = capsys.readouterr().out
    assert rc_self == 0, self_md
    assert "GO" in self_md


def test_scan_git_repository_extracts_rust_and_typescript_symbols(tmp_path: Path) -> None:
    """--from-git extracts public symbols from Rust (.rs) and TypeScript/JS (.ts) repos."""
    repo = tmp_path / "polyglot_repo"
    (repo / "crates" / "engine" / "src").mkdir(parents=True)
    (repo / "bindings" / "js" / "src").mkdir(parents=True)
    (repo / "crates" / "engine" / "src" / "lib.rs").write_text(
        "pub struct GraphEngine;\n"
        "pub enum Verdict { Go, Hold, NoGo }\n"
        "pub trait Executor {}\n"
        "pub async fn execute_cypher() {}\n"
        "pub(crate) fn internal_helper() {}\n"
        "fn private_only() {}\n",
        encoding="utf-8",
    )
    (repo / "bindings" / "js" / "src" / "client.ts").write_text(
        "export interface QueryOptions { readOnly?: boolean }\n"
        "export class RelateClient {}\n"
        "export async function openDatabase() {}\n"
        "export const DEFAULT_TIMEOUT = 5000;\n"
        "function hidden() {}\n",
        encoding="utf-8",
    )

    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.com",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.com",
        }
    )
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "Add Rust engine and TS bindings"], cwd=repo, check=True, capture_output=True, env=env)

    graph = scan_git_repository(repo)
    sym_names = {n.properties["name"] for n in graph.nodes("Symbol")}
    assert {"GraphEngine", "Verdict", "Executor", "execute_cypher", "internal_helper"}.issubset(sym_names)
    assert "private_only" not in sym_names
    assert {"QueryOptions", "RelateClient", "openDatabase", "DEFAULT_TIMEOUT"}.issubset(sym_names)
    assert "hidden" not in sym_names


def test_zero_config_git_with_markdown_adrs_sarif_and_junit_parity(tmp_path: Path) -> None:
    """Zero manual policy JSON: auto-discovers Markdown ADRs + ingests SARIF 2.1.0 + JUnit XML."""
    repo = tmp_path / "real_toolchain_repo"
    (repo / "src" / "auth").mkdir(parents=True)
    (repo / "docs" / "adr").mkdir(parents=True)
    (repo / "src" / "auth" / "login.py").write_text(
        "def authenticate(user: str) -> bool:\n    return bool(user)\n",
        encoding="utf-8",
    )
    # 3-hop YAML-frontmatter ADR chain (Relate vault style): ADR-0001 <- ADR-0002 <- ADR-0003
    (repo / "docs" / "adr" / "0001-legacy-auth.md").write_text(
        "---\ntype: adr\nstatus: superseded\ntitle: Legacy cookie auth\n---\n# Legacy\n",
        encoding="utf-8",
    )
    (repo / "docs" / "adr" / "0002-mid-auth.md").write_text(
        '---\ntype: adr\nstatus: superseded\ntitle: Interim token auth\nSUPERSEDES:\n  - "[[adr/0001-legacy-auth]]"\n---\n# Mid\n',
        encoding="utf-8",
    )
    (repo / "docs" / "adr" / "0003-final-auth.md").write_text(
        '---\ntype: adr\nstatus: accepted\ntitle: Ed25519 signed tokens\nSUPERSEDES:\n  - "[[adr/0002-mid-auth]]"\n---\n# Final\n',
        encoding="utf-8",
    )
    # MADR / Nygard style reverse reference: ADR-0004 superseded by ADR-0005
    (repo / "docs" / "adr" / "0004-old-cache.md").write_text(
        "# 0004. In-memory dict cache\n\nStatus: Superseded by ADR-0005\n",
        encoding="utf-8",
    )
    (repo / "docs" / "adr" / "0005-new-cache.md").write_text(
        "# 0005. Embedded Relate cache\n\nStatus: Accepted\n",
        encoding="utf-8",
    )
    (repo / "docs" / "architecture.md").write_text(
        "# Architecture\nLogin follows ADR-0001 and caches per ADR-0004.\n",
        encoding="utf-8",
    )

    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "Tester",
            "GIT_AUTHOR_EMAIL": "tester@example.com",
            "GIT_COMMITTER_NAME": "Tester",
            "GIT_COMMITTER_EMAIL": "tester@example.com",
        }
    )
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "Initial auth + ADR vault"], cwd=repo, check=True, capture_output=True, env=env)

    # Standard SARIF 2.1.0 report with one critical finding on src/auth/login.py
    sarif_path = tmp_path / "semgrep.sarif"
    sarif_path.write_text(
        json.dumps(
            {
                "version": "2.1.0",
                "runs": [
                    {
                        "tool": {
                            "driver": {
                                "name": "semgrep",
                                "rules": [
                                    {
                                        "id": "auth.empty-check",
                                        "properties": {"security-severity": "9.1"},
                                    }
                                ],
                            }
                        },
                        "results": [
                            {
                                "ruleId": "auth.empty-check",
                                "level": "error",
                                "message": {"text": "Weak authentication predicate"},
                                "locations": [
                                    {
                                        "physicalLocation": {
                                            "artifactLocation": {"uri": "src/auth/login.py"},
                                            "region": {"startLine": 1},
                                        },
                                        "logicalLocations": [{"name": "authenticate"}],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    # Standard JUnit XML report with passing test_login suite
    junit_path = tmp_path / "pytest.xml"
    junit_path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<testsuites><testsuite name="pytest" tests="2" failures="0" errors="0" skipped="0">'
        '<testcase classname="tests.test_login" name="test_auth_ok"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    out_mem = tmp_path / "rep-mem.json"
    rc = main([
        "check",
        str(repo),
        "--from-git",
        "--sarif",
        str(sarif_path),
        "--junit",
        str(junit_path),
        "--backend",
        "memory",
        "--out",
        str(out_mem),
    ])
    assert rc == 3
    rep_mem = json.loads(out_mem.read_text(encoding="utf-8"))
    assert rep_mem["verdict"] == "NO_GO"
    assert rep_mem["summary"]["unwaived_blockers"] == 1
    assert rep_mem["summary"]["untested_risk_surface"] == 0
    assert rep_mem["summary"]["superseded_references"] == 2
    sup_pairs = {
        (h["superseded_decision_id"], h["superseding_decision_id"], tuple(h["path"]))
        for h in rep_mem["checks"]["superseded_references"]["hits"]
    }
    assert (
        "ADR-0001",
        "ADR-0002",
        ("DocClaim:DC-DOC-docs-architecture-md-L2", "Decision:ADR-0001", "Decision:ADR-0002"),
    ) in sup_pairs
    assert (
        "ADR-0004",
        "ADR-0005",
        ("DocClaim:DC-DOC-docs-architecture-md-L2", "Decision:ADR-0004", "Decision:ADR-0005"),
    ) in sup_pairs

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    out_rel = tmp_path / "rep-rel.json"
    rc_rel = main([
        "check",
        str(repo),
        "--from-git",
        "--sarif",
        str(sarif_path),
        "--junit",
        str(junit_path),
        "--backend",
        "relate",
        "--out",
        str(out_rel),
    ])
    assert rc_rel == 3
    rep_rel = json.loads(out_rel.read_text(encoding="utf-8"))
    assert rep_rel["backend"] == "relate-sdk"
    assert {k: v for k, v in rep_rel.items() if k != "backend"} == {
        k: v for k, v in rep_mem.items() if k != "backend"
    }


def test_bundled_hold_release_fixture_and_demo_rl(tmp_path: Path) -> None:
    """Bundled fixture_repo/hold_release and demo/hold_release.rl cover HOLD + 3-hop chain."""
    out_mem = tmp_path / "hold-mem.json"
    rc = main(["check", str(HOLD_FIXTURE), "--replay", "--out", str(out_mem)])
    assert rc == 2
    rep = json.loads(out_mem.read_text(encoding="utf-8"))
    assert rep["verdict"] == "HOLD"
    assert rep["release_id"] == "rel-2.4.0-rc2"
    assert rep["summary"] == {
        "unwaived_blockers": 0,
        "artifact_provenance_drift": 0,
        "stale_doc_claims": 1,
        "superseded_references": 1,
        "untested_risk_surface": 1,
    }
    sup = rep["checks"]["superseded_references"]["hits"][0]
    assert sup["path"] == ["DocClaim:DC-02", "Decision:D-01", "Decision:D-02"]
    assert sup["context_chains"] == [["D-01", "D-02", "D-04"]]
    assert sup["superseded_decision_id"] == "D-01"
    assert sup["superseding_decision_id"] == "D-02"
    assert rep["checks"]["untested_risk_surface"]["hits"][0]["file_path"] == "src/payments/reconcile.py"

    demo_rl = PKG_ROOT / "demo" / "hold_release.rl"
    assert demo_rl.is_file()
    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    before_bytes = demo_rl.read_bytes()
    out_rl = tmp_path / "hold-rl.json"
    rc_rl = main(["check", str(demo_rl), "--out", str(out_rl)])
    assert rc_rl == 2
    assert demo_rl.read_bytes() == before_bytes
    rep_rl = json.loads(out_rl.read_text(encoding="utf-8"))
    assert rep_rl["backend"] == "relate-sdk"
    assert rep_rl["verdict"] == "HOLD"
    assert rep_rl["summary"] == rep["summary"]
    assert rep_rl["checks"] == rep["checks"]
    assert rep_rl["blast_radius"] == rep["blast_radius"]


def test_offline_viewer_zero_external_deps_and_embedded_receipts_verify() -> None:
    """viewer/index.html must be 100% offline with valid signed embedded receipts."""
    viewer = PKG_ROOT / "viewer" / "index.html"
    assert viewer.is_file()
    html = viewer.read_text(encoding="utf-8")

    # Zero external network/resource loads (only the intentional clickable outbound GitHub repo link)
    lower = html.lower()
    assert "http://" not in lower
    assert "fetch(" not in lower
    assert "<script src=" not in lower
    assert '<link rel="stylesheet"' not in lower
    assert '<img src="https://' not in lower
    assert "url(https://" not in lower
    # Any https:// occurrence must solely be the intentional GitHub repo anchor href
    https_stripped = lower.replace('href="https://github.com/niclasj79/release-check"', "")
    assert "https://" not in https_stripped

    # Inline SVG favicon + calm default "None selected" landing state present
    assert '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,' in html
    assert 'id="welcomePanel"' in html and '<div id="reportWorkspace" hidden>' in html
    assert 'data-sample="none"' in html

    # Parse embedded signed samples JSON block and verify every sample via Python Ed25519 verifier
    marker = '<script id="embeddedSamples" type="application/json">'
    start = html.index(marker) + len(marker)
    end = html.index("</script>", start)
    samples = json.loads(html[start:end].strip())
    assert set(samples.keys()) == {"failing", "hold", "clean", "relate"}

    expected_verdicts = {"failing": "NO_GO", "hold": "HOLD", "clean": "GO", "relate": "HOLD"}
    for key, exp_verdict in expected_verdicts.items():
        env = samples[key]
        assert env["payload"]["verdict"] == exp_verdict
        assert env["payload_type"] == "release_verdict"
        res = verify_verdict_receipt(env)
        assert res["valid"] is True, f"Embedded sample {key!r} failed Ed25519 verification: {res}"

    # Verify canonical JSON + WebCrypto verification logic in viewer JS matches under Node (if available)
    if shutil.which("node"):
        node_script = r"""
const fs = require('fs');
const html = fs.readFileSync(process.argv[1], 'utf8');
const sMarker = '<script id="embeddedSamples" type="application/json">';
const sStart = html.indexOf(sMarker) + sMarker.length;
const sEnd = html.indexOf('</script>', sStart);
const samples = JSON.parse(html.slice(sStart, sEnd).trim());
// Extract pure canonicalJsonString + verifyReceiptEnvelope functions by executing a lightweight DOM stub
const jsStart = html.indexOf('<script>', sEnd) + '<script>'.length;
const jsEnd = html.lastIndexOf('</script>');
const code = html.slice(jsStart, jsEnd);
const fnStart = code.indexOf('function canonicalJsonString');
const fnEnd = code.indexOf('/* ---- Data Normalization ---- */');
const helpers = code.slice(fnStart, fnEnd);
const PROTECTED_FIELDS = ["attestation_version","payload_type","payload_hash","signed_at","signed_by","key_id","public_key"];
const SMALL_ORDER_HEX = new Set([
  "0000000000000000000000000000000000000000000000000000000000000000",
  "0100000000000000000000000000000000000000000000000000000000000000",
  "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
  "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
  "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
  "edffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
  "eeffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
]);
const runner = new Function('PROTECTED_FIELDS', 'SMALL_ORDER_HEX', helpers + '\nreturn { verifyReceiptEnvelope };');
const { verifyReceiptEnvelope } = runner(PROTECTED_FIELDS, SMALL_ORDER_HEX);
(async () => {
  for (const [k, env] of Object.entries(samples)) {
    const ok = await verifyReceiptEnvelope(env);
    if (!ok.valid) throw new Error('Node WebCrypto verify failed on ' + k + ': ' + JSON.stringify(ok));
    const tampered = structuredClone(env);
    tampered.payload.verdict = tampered.payload.verdict === 'GO' ? 'NO_GO' : 'GO';
    const bad = await verifyReceiptEnvelope(tampered);
    if (bad.valid || bad.payloadOk) throw new Error('Node WebCrypto missed tamper on ' + k);
  }
  console.log('NODE_VIEWER_WEBCRYPTO_OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        proc = subprocess.run(
            ["node", "-e", node_script, str(viewer)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Node WebCrypto viewer check failed:\n{proc.stderr}\n{proc.stdout}"
        assert "NODE_VIEWER_WEBCRYPTO_OK" in proc.stdout


def test_cli_prints_clean_single_line_error_without_traceback(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI operational errors return exit code 1 with a single clean error line (no Python traceback)."""
    missing_rl = tmp_path / "does_not_exist.rl"
    rc = main(["check", str(missing_rl)])
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.err.startswith("error: ")
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out


def test_expired_waiver_blocks_release_in_both_relate_and_memory(tmp_path: Path) -> None:
    """Time-bounded waivers expire when expires_at < release.created_at (exact Relate parity)."""
    expired_dir = tmp_path / "expired_waiver"
    shutil.copytree(CLEAN_FIXTURE, expired_dir)
    manifest_path = expired_dir / "release-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    # clean_release created_at is 2026-12-01T08:00:00Z; expire D-03 (which waives F-03) on 2026-11-15
    for dec in manifest["decisions"]:
        if dec["id"] == "D-03":
            dec["expires_at"] = "2026-11-15T00:00:00Z"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    graph = scan_release_directory(expired_dir)
    rep_mem = evaluate_release(graph, backend="memory", replay=False)
    assert rep_mem["verdict"] == "NO_GO"
    assert rep_mem["summary"]["unwaived_blockers"] == 1
    assert rep_mem["checks"]["unwaived_blockers"]["hits"][0]["finding_id"] == "F-03"

    from release_check.analyze import explain_entity

    exp_f = explain_entity(graph, "F-03", backend="memory")
    assert any("expired at 2026-11-15T00:00:00Z" in n for n in exp_f["causal_notes"])
    exp_d = explain_entity(graph, "D-03", backend="memory")
    assert any("EXPIRED" in n for n in exp_d["causal_notes"])

    # Future valid_until keeps waiver active -> GO
    for dec in manifest["decisions"]:
        if dec["id"] == "D-03":
            dec.pop("expires_at", None)
            dec["valid_until"] = "2027-01-01T00:00:00Z"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    graph_future = scan_release_directory(expired_dir)
    assert evaluate_release(graph_future, backend="memory")["verdict"] == "GO"

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    rep_rel = evaluate_release(graph, backend="relate")
    assert rep_rel["backend"] == "relate-sdk"
    assert rep_rel["verdict"] == "NO_GO"
    assert rep_rel["summary"] == rep_mem["summary"]
    assert rep_rel["checks"] == rep_mem["checks"]
    assert evaluate_release(graph_future, backend="relate")["verdict"] == "GO"


def test_export_minimal_proof_subgraph_preserves_verdict_and_reduces_graph(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--export-proof emits a smaller causal proof subgraph with verified exact verdict parity."""
    proof_json = tmp_path / "failing-proof.json"
    out_full = tmp_path / "full-report.json"
    rc = main([
        "check",
        str(FAILING_FIXTURE),
        "--replay",
        "--out",
        str(out_full),
        "--export-proof",
        str(proof_json),
    ])
    assert rc == 3
    err = capsys.readouterr().err
    assert "Proof artifact exported:" in err
    assert proof_json.is_file()

    full_graph = scan_release_directory(FAILING_FIXTURE)
    proof_graph = ReleaseGraph.load_snapshot(proof_json)
    assert len(proof_graph.nodes()) < len(full_graph.nodes())
    assert len(proof_graph.edges()) < len(full_graph.edges())

    full_rep = json.loads(out_full.read_text(encoding="utf-8"))
    proof_rep = evaluate_release(proof_graph, backend="memory", replay=True)
    assert proof_rep["verdict"] == full_rep["verdict"] == "NO_GO"
    assert proof_rep["summary"] == full_rep["summary"]
    assert proof_rep["checks"] == full_rep["checks"]

    try:
        import relate  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return

    proof_rl = tmp_path / "failing-proof.rl"
    rc_rl = main([
        "check",
        str(PKG_ROOT / "demo" / "failing_release.rl"),
        "--export-proof",
        str(proof_rl),
    ])
    assert rc_rl == 3
    assert proof_rl.is_file()

    out_recheck = tmp_path / "proof-recheck.json"
    rc_recheck = main(["check", str(proof_rl), "--out", str(out_recheck)])
    assert rc_recheck == 3
    recheck_rep = json.loads(out_recheck.read_text(encoding="utf-8"))
    assert recheck_rep["verdict"] == "NO_GO"
    assert recheck_rep["summary"] == full_rep["summary"]
    assert recheck_rep["checks"] == full_rep["checks"]


def test_discover_markdown_adrs_parses_yaml_superseded_by_frontmatter(tmp_path: Path) -> None:
    """YAML frontmatter superseded_by links newer ADR -> older ADR while ignoring null."""
    from release_check.importers import discover_markdown_adrs_and_docs

    adr_dir = tmp_path / "docs" / "adr"
    adr_dir.mkdir(parents=True)
    (adr_dir / "ADR-0001-old-policy.md").write_text(
        "---\n"
        "id: ADR-0001\n"
        "title: Legacy policy\n"
        "status: superseded\n"
        "supersedes: []\n"
        "superseded_by: ADR-0002\n"
        "---\n\n"
        "# ADR-0001: Legacy policy\n",
        encoding="utf-8",
    )
    (adr_dir / "ADR-0002-current-policy.md").write_text(
        "---\n"
        "id: ADR-0002\n"
        "title: Current policy\n"
        "status: active\n"
        "supersedes: []\n"
        "superseded_by: null\n"
        "---\n\n"
        "# ADR-0002: Current policy\n",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "guide.md").write_text(
        "See ADR-0001 for the legacy behavior.\n",
        encoding="utf-8",
    )

    overlay = discover_markdown_adrs_and_docs(tmp_path)
    by_id = {d["id"]: d for d in overlay["decisions"]}
    assert by_id["ADR-0002"]["supersedes"] == ["ADR-0001"]
    assert by_id["ADR-0001"]["supersedes"] == []
    assert any("ADR-0001" in dc["references_decisions"] for dc in overlay["doc_claims"])


FIXTURES = PKG_ROOT / "tests" / "fixtures"


def test_new_receipts_are_typed_release_verdict() -> None:
    env = sign_verdict_receipt({"verdict": "GO"})
    assert env["payload_type"] == "release_verdict"
    res = verify_verdict_receipt(env)
    assert res["valid"] is True
    assert res["payload_type"] == "release_verdict"


def test_legacy_portable_artifact_receipts_still_verify() -> None:
    """Receipts signed before 2026-12-07 carry the old type and must stay valid."""
    env = json.loads((FIXTURES / "legacy_portable_artifact.receipt.json").read_text(encoding="utf-8"))
    assert env["payload_type"] == "portable_artifact"
    assert verify_verdict_receipt(env)["valid"] is True


def test_tldrg_render_trace_vector_verifies_and_tamper_fails() -> None:
    """Conformance vector signed by TLDR-G's own signer: the shared envelope checks here too."""
    env = json.loads((FIXTURES / "tldrg_render_trace.receipt.json").read_text(encoding="utf-8"))
    res = verify_verdict_receipt(env)
    assert res["valid"] is True, res
    assert res["payload_type"] == "render_trace"
    env["payload"]["citations"][0]["text"] = env["payload"]["citations"][0]["text"].replace("revoked", "kept")
    tampered = verify_verdict_receipt(env)
    assert tampered["valid"] is False
    assert "payload hash mismatch" in tampered["reason"]





