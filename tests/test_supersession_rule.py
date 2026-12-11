"""Clause-aware supersession, citing-line identity, and backend/proof parity."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from release_check.analyze import explain_entity
from release_check.cli import main
from release_check.graph import ReleaseGraph, RelateGraphStore, extract_minimal_proof_graph
from release_check.importers import adr_section_references, discover_markdown_adrs_and_docs, is_historical_reference
from release_check.scanner import _apply_overlay_entities
from release_check.verdict import evaluate_release


FIXTURES = Path(__file__).parent / "fixtures" / "supersession"


def fixture_graph(scenario: str) -> ReleaseGraph:
    overlay = discover_markdown_adrs_and_docs(FIXTURES / scenario)
    graph = ReleaseGraph("supersession-rule", "fixture")
    graph.add_node("Release", graph.release_id, version="fixture", created_at="2026-12-01T00:00:00Z")
    _apply_overlay_entities(graph, graph.release_id, overlay)
    return graph


@pytest.mark.parametrize("scenario,classes,verdict,hold_count", [
    ("partial", ["clause_untouched", "partial_review"], "GO", 0),
    ("single", ["superseded_single", "superseded_single"], "HOLD", 2),
    ("clause_match", ["clause_match"], "HOLD", 1),
    ("historical", ["historical"], "GO", 0),
])
def test_fixture_verdicts_and_line_evidence(scenario, classes, verdict, hold_count):
    graph = fixture_graph(scenario)
    with RelateGraphStore(graph, backend="memory") as store:
        rows = store.run_query("superseded_references")
    assert [r["classification"] for r in rows] == classes
    assert all(r["line_number"] >= 1 and r["line_text"] for r in rows)
    for row in rows:
        path = FIXTURES / scenario / row["doc_path"]
        assert path.read_text(encoding="utf-8").splitlines()[row["line_number"] - 1] == row["line_text"]
        assert row["hold"] == (row["classification"] in {"superseded_single", "clause_match"})
        assert row["disposition"] == ("HOLD" if row["hold"] else "review candidate")
    report = evaluate_release(graph, backend="memory")
    assert report["verdict"] == verdict
    check = report["checks"]["superseded_references"]
    assert check["count"] == report["summary"]["superseded_references"] == hold_count
    assert len(check["review_candidates"]) == len(rows) - hold_count
    assert sum(check["class_counts"].values()) == len(rows)


def test_importer_preserves_repeated_lines_and_successor_clause_evidence():
    partial = discover_markdown_adrs_and_docs(FIXTURES / "partial")
    decisions = {d["id"]: d for d in partial["decisions"]}
    assert decisions["ADR-0002"]["supersedes"] == ["ADR-0001"]
    assert decisions["ADR-0002"]["section_references"] == ["ADR-0001§2"]
    assert decisions["ADR-0001"]["supersedes"] == []
    claims = discover_markdown_adrs_and_docs(FIXTURES / "single")["doc_claims"]
    assert [c["line_number"] for c in claims] == [3, 4]
    assert claims[0]["line_text"] == claims[1]["line_text"]
    assert claims[0]["id"] != claims[1]["id"]


def test_section_context_and_ambiguous_old_decisions():
    assert adr_section_references("[ADR-0227](./0227.md) §06.2") == ["ADR-0227§6.2"]
    assert adr_section_references("ADR-0227\n§6") == ["ADR-0227§6"]
    assert adr_section_references("§6", fallback_adr="ADR-0227") == ["ADR-0227§6"]
    assert adr_section_references("§6") == []
    assert adr_section_references("ADR-0227 §6 and ADR-0300 §2") == ["ADR-0227§6", "ADR-0300§2"]
    assert adr_section_references("ADR-0227\n\n§6") == []


@pytest.mark.parametrize("path,line", [
    ("CHANGELOG.md", "ADR-0001"), ("HISTORY-old.md", "ADR-0001"),
    ("docs/release-notes.md", "ADR-0001"), ("docs/archive/policy.md", "ADR-0001"),
    ("docs/release-notes/v1.md", "ADR-0001"),
    ("docs/changelog/policy.md", "ADR-0001"), ("docs/guide.md", "ADR-0001 was replaced"),
    ("docs/guide.md", "ADR-0001 is superseded"), ("docs/guide.md", "Historical ADR-0001"),
    ("docs/guide.md", "Formerly ADR-0001"),
])
def test_historical_paths_and_lines(path, line):
    assert is_historical_reference(path, line)


def test_historical_line_takes_precedence_over_matching_clause():
    graph = fixture_graph("clause_match")
    claim = graph.nodes("DocClaim")[0]
    props = {k: v for k, v in claim.properties.items() if k != "id"}
    props.update(historical=True, line_text="Formerly ADR-0001 §2")
    graph.add_node("DocClaim", claim.node_id, **props)
    report = evaluate_release(graph, backend="memory")
    assert report["verdict"] == "GO"
    assert report["checks"]["superseded_references"]["review_candidates"][0]["classification"] == "historical"


@pytest.mark.parametrize("scenario", ["partial", "single", "clause_match", "historical"])
def test_sdk_replay_and_proof_parity(scenario, tmp_path):
    pytest.importorskip("relate")
    graph = fixture_graph(scenario)
    memory = evaluate_release(graph, backend="memory")
    path = tmp_path / "full.rl"
    native = evaluate_release(graph, backend="relate", db_path=path)
    assert {k: v for k, v in native.items() if k != "backend"} == {
        k: v for k, v in memory.items() if k != "backend"
    }
    reopened = ReleaseGraph.from_relate_db(path)
    readonly = evaluate_release(reopened, read_only_db=path, backend="relate")
    assert readonly == native
    proof, _ = extract_minimal_proof_graph(graph, memory)
    proof_report = evaluate_release(proof, backend="memory")
    assert proof_report["checks"] == memory["checks"]
    assert proof_report["verdict"] == memory["verdict"]


def test_cli_native_query_matches_sdk_and_memory(tmp_path):
    pytest.importorskip("relate")
    if not shutil.which("relate"):
        pytest.skip("relate CLI is not on PATH")
    graph = fixture_graph("partial")
    path = tmp_path / "cli.rl"
    with RelateGraphStore(graph, backend="relate", db_path=path) as store:
        expected = store.run_query("superseded_references")
    # Force the existing CLI execution adapter without hiding the installed SDK.
    with RelateGraphStore(graph, backend="memory") as store:
        store.backend = "relate-cli"
        store.db_path = path
        assert store.run_query("superseded_references") == expected
    with RelateGraphStore(graph, backend="memory") as store:
        assert store.run_query("superseded_references") == expected


def test_transitive_heads_are_only_context_and_explain_uses_direct_successors():
    graph = fixture_graph("single")
    graph.add_node("Decision", "ADR-0003", title="Later, different scope")
    graph.add_edge("SUPERSEDES", "Decision", "ADR-0003", "Decision", "ADR-0002")
    report = evaluate_release(graph, backend="memory")
    row = report["checks"]["superseded_references"]["hits"][0]
    assert row["replaced_by"] == ["ADR-0002"]
    assert row["superseding_decision_id"] == "ADR-0002"
    assert row["path"][-1] == "Decision:ADR-0002"
    assert row["context_chains"] == [["ADR-0001", "ADR-0002", "ADR-0003"]]
    notes = explain_entity(graph, "Decision:ADR-0001", backend="memory")["causal_notes"]
    assert not any("governing" in note for note in notes)
    assert any("replaced by (direct): ADR-0002" in note for note in notes)
    assert any("context only" in note for note in notes)


def test_cycles_still_report_direct_evidence_and_bound_context():
    graph = fixture_graph("single")
    graph.add_edge("SUPERSEDES", "Decision", "ADR-0001", "Decision", "ADR-0002")
    with RelateGraphStore(graph, backend="memory") as store:
        rows = store.run_query("superseded_references")
    assert rows and rows[0]["replaced_by"] == ["ADR-0002"]
    assert rows[0]["context_chains"] == [["ADR-0001", "ADR-0002"]]


@pytest.mark.parametrize("scenario,expected", [("partial", 0), ("single", 2), ("historical", 0), ("clause_match", 2)])
def test_cli_exit_codes_for_isolated_rule(scenario, expected, tmp_path):
    snapshot = tmp_path / "graph.json"
    output = tmp_path / "report.json"
    fixture_graph(scenario).save_snapshot(snapshot)
    assert main(["check", str(snapshot), "--replay", "--format", "json", "--out", str(output)]) == expected
    assert json.loads(output.read_text(encoding="utf-8"))["summary"]["unwaived_blockers"] == 0


def test_missing_explicit_adr_input_fails_loud(tmp_path):
    with pytest.raises(FileNotFoundError, match="ADR directory not found"):
        discover_markdown_adrs_and_docs(tmp_path, adr_dirs=["missing"])
