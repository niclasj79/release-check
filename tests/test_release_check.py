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
from release_check.scanner import scan_release_directory
from release_check.verdict import REPORT_SCHEMA, evaluate_release

PKG_ROOT = Path(__file__).resolve().parents[1]
FAILING_FIXTURE = PKG_ROOT / "fixture_repo" / "failing_release"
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

    # Untested high-risk surface: ledger.py (TS-payments failed)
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
    assert main(["verify", str(valid_path)]) == 0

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
