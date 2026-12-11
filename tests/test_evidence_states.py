"""Evidence absence must remain visible and must never masquerade as PASS."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from release_check.cli import main
from release_check.formatters import format_check_markdown, format_check_text
from release_check.graph import ReleaseGraph
from release_check.receipt import sign_verdict_receipt, verify_verdict_receipt
from release_check.scanner import scan_release_directory
from release_check.verdict import HAZARD_SEVERITY, evaluate_release


ROOT = Path(__file__).resolve().parents[1]


def _without_evidence(**release_properties: object) -> ReleaseGraph:
    graph = ReleaseGraph("missing-evidence")
    graph.add_node("Release", graph.release_id, **release_properties)
    graph.add_node("Commit", "commit", committed_at="2026-12-01T00:00:00Z")
    graph.add_node("File", "src/security.py", path="src/security.py", risk_tier="high")
    graph.add_edge("INCLUDES", "Release", graph.release_id, "Commit", "commit")
    graph.add_edge("TOUCHES", "Commit", "commit", "File", "src/security.py")
    return graph


@pytest.mark.parametrize("policy, verdict", [({}, "HOLD"), ({"strict_evidence": True}, "HOLD")])
def test_missing_evidence_advisory_and_strict(policy: dict, verdict: str) -> None:
    report = evaluate_release(_without_evidence(), replay=True, policy=policy)

    assert report["verdict"] == verdict
    assert report["evidence_states"] == {name: "UNKNOWN" for name in HAZARD_SEVERITY}
    assert report["not_checked"] == list(HAZARD_SEVERITY)
    # Keep the query's existing count/hits for consumers, but do not claim tests ran.
    coverage = report["checks"]["untested_risk_surface"]
    assert report["summary"]["untested_risk_surface"] == coverage["count"] == len(coverage["hits"]) == 1
    assert coverage["count_label"] == "high-risk files with no JUnit attached"
    assert "no TestSuite nodes" in coverage["not_checked_reason"]
    assert report["strict_evidence"] == bool(policy.get("strict_evidence"))


def test_completely_empty_graph_has_no_passing_checks() -> None:
    report = evaluate_release(ReleaseGraph("empty"), replay=True)
    assert report["verdict"] == "GO"
    assert set(report["evidence_states"].values()) == {"UNKNOWN"}
    assert all(count == 0 for count in report["summary"].values())
    assert evaluate_release(
        ReleaseGraph("empty"), replay=True, policy={"strict_evidence": True}
    )["verdict"] == "HOLD"


def test_release_node_preserves_policy_and_empty_sarif_through_snapshot(tmp_path: Path) -> None:
    graph = _without_evidence(strict_evidence=True, sarif_supplied=True)
    path = graph.save_snapshot(tmp_path / "snapshot.json")
    report = evaluate_release(ReleaseGraph.load_snapshot(path), replay=True)
    assert report["strict_evidence"] is True
    assert report["verdict"] == "HOLD"
    assert report["evidence_states"]["unwaived_blockers"] == "PASS"
    assert "unwaived_blockers" not in report["not_checked"]


def test_explicit_empty_sarif_is_checked_but_absence_is_unknown() -> None:
    graph = _without_evidence()
    absent = evaluate_release(graph, replay=True)
    supplied = evaluate_release(graph, replay=True, sarif_supplied=True)
    assert absent["evidence_states"]["unwaived_blockers"] == "UNKNOWN"
    assert supplied["evidence_states"]["unwaived_blockers"] == "PASS"
    assert supplied["summary"] == absent["summary"]


@pytest.mark.parametrize(
    "label, rule",
    [
        ("Finding", "unwaived_blockers"),
        ("Artifact", "artifact_provenance_drift"),
        ("DocClaim", "stale_doc_claims"),
        ("Decision", "superseded_references"),
        ("TestSuite", "untested_risk_surface"),
    ],
)
def test_each_missing_evidence_class_is_unknown(label: str, rule: str) -> None:
    data = scan_release_directory(ROOT / "fixture_repo" / "clean_release").to_dict()
    data["nodes"] = [node for node in data["nodes"] if node["label"] != label]
    data["edges"] = [
        edge for edge in data["edges"]
        if label not in (edge["src_label"], edge["dst_label"])
    ]
    report = evaluate_release(ReleaseGraph.from_dict(data), replay=True)
    assert report["evidence_states"][rule] == "UNKNOWN"
    assert report["not_checked"] == [rule]


@pytest.mark.parametrize("fixture, verdict", [("failing_release", "NO_GO"), ("hold_release", "HOLD"), ("clean_release", "GO")])
def test_complete_fixtures_keep_verdicts(fixture: str, verdict: str) -> None:
    report = evaluate_release(
        scan_release_directory(ROOT / "fixture_repo" / fixture),
        replay=True,
        policy={"strict_evidence": True},
    )
    assert report["verdict"] == verdict
    assert report["not_checked"] == []
    assert report["evidence_states"] == {
        name: "FAIL" if count else "PASS" for name, count in report["summary"].items()
    }


@pytest.mark.parametrize("fixture, verdict, exit_code", [("failing_release", "NO_GO", 3), ("hold_release", "HOLD", 2), ("clean_release", "GO", 0)])
def test_demo_database_verdicts_and_json(fixture: str, verdict: str, exit_code: int, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("relate")
    assert main(["check", str(ROOT / "demo" / f"{fixture}.rl"), "--format", "json"]) == exit_code
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"] == verdict
    assert report["not_checked"] == []
    assert set(report["evidence_states"].values()) <= {"PASS", "FAIL"}


def test_strict_missing_evidence_does_not_downgrade_no_go() -> None:
    graph = _without_evidence()
    graph.add_node("Finding", "blocker", severity="critical", title="Blocker")
    graph.add_edge("FLAGS", "Finding", "blocker", "File", "src/security.py")
    report = evaluate_release(graph, replay=True, policy={"strict_evidence": True})
    assert report["verdict"] == "NO_GO"
    assert report["evidence_states"]["unwaived_blockers"] == "FAIL"
    assert "untested_risk_surface" in report["not_checked"]


@pytest.mark.parametrize("formatter", [format_check_text, format_check_markdown])
def test_human_formats_show_missing_evidence_before_hazards(formatter) -> None:
    report = evaluate_release(_without_evidence(), replay=True)
    rendered = formatter(report)
    assert "Evidence checked / not checked" in rendered
    assert "Evidence checked: none" in rendered
    assert "Evidence not checked:" in rendered
    assert "unwaived_blockers: UNKNOWN" in rendered
    assert "1 high-risk files with no JUnit attached" in rendered
    assert "Advisory: missing evidence does not change the verdict." in rendered
    hazards = "| Check |" if formatter is format_check_markdown else "Hazards:"
    assert rendered.index("Evidence checked / not checked") < rendered.index(hazards)
    assert "✅" not in rendered
    assert "Multi-Hop Evidence Paths" not in rendered
    strict = evaluate_release(_without_evidence(), replay=True, policy={"strict_evidence": True})
    assert "Strict evidence: missing required evidence imposes at least HOLD." in formatter(strict)


@pytest.mark.parametrize("field, value", [("evidence_states", {}), ("not_checked", []), ("strict_evidence", True)])
def test_receipts_sign_new_evidence_fields_and_reject_tampering(field: str, value: object) -> None:
    report = evaluate_release(_without_evidence(), replay=True)
    envelope = sign_verdict_receipt(report, signed_at="2026-12-01T00:00:00+00:00")
    assert envelope["payload"]["evidence_states"] == report["evidence_states"]
    assert envelope["payload"]["not_checked"] == report["not_checked"]
    assert verify_verdict_receipt(envelope)["valid"] is True
    tampered = copy.deepcopy(envelope)
    tampered["payload"][field] = value
    assert verify_verdict_receipt(tampered)["valid"] is False


def test_no_evidence_never_yields_go_with_untested_high_risk_files() -> None:
    """Untested high-risk files hold even when no evidence of any kind is attached."""
    report = evaluate_release(_without_evidence(), replay=True)
    assert report["summary"]["untested_risk_surface"] >= 1
    assert report["evidence_states"]["untested_risk_surface"] == "UNKNOWN"
    assert report["verdict"] != "GO"


def test_evidence_presence_means_the_evidence_the_rule_uses() -> None:
    """Bare nodes (citation-only DocClaim, uncovering suite, digest-less artifact) are not evidence."""
    graph = _without_evidence()
    graph.add_node("Decision", "ADR-1", title="x", decided_at="2026-01-01T00:00:00Z")
    graph.add_node("DocClaim", "DC-cite", doc_path="a.md", claim_text="see ADR-1",
                   verified_at="", source_sha="")
    graph.add_node("TestSuite", "TS-1", name="t", status="passed")
    graph.add_node("Artifact", "A-1", name="a", built_at="2026-01-01T00:00:00Z")
    graph.add_edge("BUILDS", "Release", graph.release_id, "Artifact", "A-1")
    report = evaluate_release(graph, replay=True, policy={"strict_evidence": True})
    states = report["evidence_states"]
    assert states["stale_doc_claims"] == "UNKNOWN"
    assert states["untested_risk_surface"] == "UNKNOWN"
    assert states["artifact_provenance_drift"] == "UNKNOWN"
    assert states["superseded_references"] == "PASS"
    assert report["verdict"] == "HOLD"

    # Give each rule the evidence it actually reads: all three become checked.
    graph.add_node("DocClaim", "DC-real", doc_path="b.md", claim_text="c",
                   verified_at="2026-01-01T00:00:00Z", source_sha="")
    graph.add_edge("DOCUMENTS", "DocClaim", "DC-real", "File", "src/security.py", source_sha="")
    graph.add_edge("COVERS", "TestSuite", "TS-1", "File", "src/security.py")
    graph.add_edge("DERIVES_FROM", "Artifact", "A-1", "File", "src/security.py", input_sha256="abc")
    states = evaluate_release(graph, replay=True)["evidence_states"]
    assert states["stale_doc_claims"] in {"PASS", "FAIL"}
    assert states["untested_risk_surface"] in {"PASS", "FAIL"}
    assert states["artifact_provenance_drift"] in {"PASS", "FAIL"}


def test_finding_and_artifact_count_only_on_the_path_their_query_reads() -> None:
    graph = _without_evidence()
    # Finding that exists but flags a file no release commit touched; Artifact not built by the Release
    graph.add_node("File", "elsewhere.py", path="elsewhere.py", risk_tier="low", sha256="s")
    graph.add_node("Finding", "F-off", severity="critical", title="off path")
    graph.add_edge("FLAGS", "Finding", "F-off", "File", "elsewhere.py")
    graph.add_node("Artifact", "A-unbuilt", name="a", built_at="2026-01-01T00:00:00Z")
    graph.add_edge("DERIVES_FROM", "Artifact", "A-unbuilt", "File", "src/security.py", input_sha256="abc")
    states = evaluate_release(graph, replay=True)["evidence_states"]
    assert states["unwaived_blockers"] == "UNKNOWN"
    assert states["artifact_provenance_drift"] == "UNKNOWN"

    # On the path: a finding on a touched file, an artifact the release builds
    graph.add_node("Finding", "F-on", severity="low", title="on path")
    graph.add_edge("FLAGS", "Finding", "F-on", "File", "src/security.py")
    graph.add_edge("BUILDS", "Release", graph.release_id, "Artifact", "A-unbuilt")
    states = evaluate_release(graph, replay=True)["evidence_states"]
    assert states["unwaived_blockers"] == "PASS"
    assert states["artifact_provenance_drift"] in {"PASS", "FAIL"}
