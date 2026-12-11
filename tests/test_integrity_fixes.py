"""Integration-review fixes: persisted strictness, SARIF fail-loud, proof export, backend parity."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from release_check.cli import main

relate = pytest.importorskip("relate")

EMPTY_SARIF = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "t"}}, "results": []}]}


def _git_repo(tmp_path: Path, *, policy: dict | None = None) -> Path:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "auth.py").write_text("def check():\n    return True\n", encoding="utf-8")
    if policy is not None:
        (repo / "release-policy.json").write_text(json.dumps(policy), encoding="utf-8")
    env = dict(os.environ, GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@e.x",
               GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@e.x")
    for cmd in (["git", "init"], ["git", "add", "."], ["git", "commit", "-m", "init"]):
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True, env=env)
    return repo


def test_strict_policy_and_sarif_survive_export_and_recheck(tmp_path: Path, capsys) -> None:
    repo = _git_repo(tmp_path, policy={"strict_evidence": True})
    sarif = tmp_path / "empty.sarif"
    sarif.write_text(json.dumps(EMPTY_SARIF), encoding="utf-8")
    rl = tmp_path / "exported.rl"
    snap = tmp_path / "snap.json"
    # auto-discovered release-policy.json strict_evidence applies on the first check
    assert main(["check", str(repo), "--from-git", "--sarif", str(sarif), "--db", str(rl),
                 "--format", "json"]) == 2
    first = json.loads(capsys.readouterr().out)
    assert first["strict_evidence"] is True
    assert first["evidence_states"]["unwaived_blockers"] == "PASS"  # empty SARIF is evidence
    # re-check the exported database and a snapshot with no flags: still strict HOLD
    assert main(["check", str(rl), "--format", "json"]) == 2
    again = json.loads(capsys.readouterr().out)
    assert again["strict_evidence"] is True
    assert again["evidence_states"]["unwaived_blockers"] == "PASS"
    assert main(["scan", str(repo), "--from-git", "--sarif", str(sarif), "--out", str(snap)]) == 0
    capsys.readouterr()
    assert main(["check", str(snap), "--format", "json", "--replay"]) == 2
    snapped = json.loads(capsys.readouterr().out)
    assert snapped["strict_evidence"] is True
    assert snapped["evidence_states"]["unwaived_blockers"] == "PASS"


@pytest.mark.parametrize("kind", ["snapshot", "directory", "rl"])
def test_sarif_on_target_that_cannot_ingest_it_fails_loud(tmp_path: Path, capsys, kind: str) -> None:
    root = Path(__file__).resolve().parents[1]
    target = {
        "directory": root / "fixture_repo" / "clean_release",
        "rl": root / "demo" / "clean_release.rl",
        "snapshot": None,
    }[kind]
    if target is None:
        target = tmp_path / "s.json"
        assert main(["scan", str(root / "fixture_repo" / "clean_release"), "--out", str(target)]) == 0
        capsys.readouterr()
    assert main(["check", str(target), "--sarif", str(tmp_path / "nonexistent.sarif")]) == 1
    assert "--sarif can only be ingested with --from-git" in capsys.readouterr().err


@pytest.mark.parametrize("scenario", ["partial", "historical", "single"])
@pytest.mark.parametrize("strict", [False, True])
def test_relate_what_if_matches_memory_verdict_logic(scenario: str, strict: bool) -> None:
    """Review candidates must not hold, and strict evidence must escalate, on both backends."""
    from release_check.simulate import simulate_what_if
    from tests.test_supersession_rule import fixture_graph

    graph = fixture_graph(scenario)
    if strict:
        graph.get_node("Release", graph.release_id).properties["strict_evidence"] = True
    decision = graph.nodes("Decision")[0].node_id
    mem = simulate_what_if(graph, backend="memory", revoke_decisions=[decision])
    rel = simulate_what_if(graph, backend="relate", revoke_decisions=[decision])
    assert rel["backend"] == "relate-sdk"
    for side in ("baseline", "simulated"):
        assert rel[side]["verdict"] == mem[side]["verdict"]
        assert rel[side]["summary"] == mem[side]["summary"]
        assert rel[side]["evidence_states"] == mem[side]["evidence_states"]
        assert rel[side]["strict_evidence"] == mem[side]["strict_evidence"] == strict
        rc_rel = rel[side]["checks"]["superseded_references"]
        rc_mem = mem[side]["checks"]["superseded_references"]
        assert rc_rel["review_count"] == rc_mem["review_count"]
        assert rc_rel["class_counts"] == rc_mem["class_counts"]
    if strict:
        assert rel["simulated"]["verdict"] == "HOLD"


@pytest.mark.parametrize("suffix", [".json", ".rl"])
def test_rejected_proof_export_leaves_no_file(tmp_path: Path, monkeypatch, capsys, suffix: str) -> None:
    import release_check.cli as cli_mod
    from release_check.graph import ReleaseGraph

    root = Path(__file__).resolve().parents[1]

    def broken_proof(graph, report):
        stub = ReleaseGraph(graph.release_id, graph.version)
        stub.add_node("Release", graph.release_id)
        return stub, {"proof_nodes": 1, "full_nodes": 1, "proof_edges": 0,
                      "full_edges": 0, "reduction_pct": 0}

    monkeypatch.setattr(cli_mod, "extract_minimal_proof_graph", broken_proof)
    out = tmp_path / f"proof{suffix}"
    rc = main(["check", str(root / "fixture_repo" / "failing_release"),
               "--export-proof", str(out), "--format", "json"])
    assert rc == 1
    assert "parity check failed" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_accepted_proof_export_is_moved_into_place(tmp_path: Path, capsys) -> None:
    root = Path(__file__).resolve().parents[1]
    out = tmp_path / "proof.rl"
    assert main(["check", str(root / "fixture_repo" / "failing_release"),
                 "--export-proof", str(out), "--format", "json"]) == 3
    capsys.readouterr()
    assert out.is_file()
    assert [p.name for p in tmp_path.iterdir()] == ["proof.rl"]


def test_default_demo_is_green_ci_but_blocked() -> None:
    """The viewer says 'CI passed' only because every suite in the report passes."""
    from release_check.graph import ReleaseGraph
    from release_check.verdict import evaluate_release

    root = Path(__file__).resolve().parents[1]
    db = root / "demo" / "failing_release.rl"
    report = evaluate_release(ReleaseGraph.from_relate_db(db), read_only_db=db, backend="relate")
    assert report["verdict"] == "NO_GO"
    status = report["test_suite_status"]
    assert status["total"] > 0 and status["passed"] == status["total"]
    assert report["summary"]["untested_risk_surface"] == 1


def test_failed_export_removes_only_its_own_temp_and_keeps_lookalikes(tmp_path: Path, monkeypatch, capsys) -> None:
    import release_check.cli as cli_mod
    from release_check.graph import ReleaseGraph

    root = Path(__file__).resolve().parents[1]

    def broken_proof(graph, report):
        stub = ReleaseGraph(graph.release_id, graph.version)
        stub.add_node("Release", graph.release_id)
        return stub, {"proof_nodes": 1, "full_nodes": 1, "proof_edges": 0,
                      "full_edges": 0, "reduction_pct": 0}

    monkeypatch.setattr(cli_mod, "extract_minimal_proof_graph", broken_proof)
    lookalikes = [tmp_path / ".proof.partial.json", tmp_path / ".proof.partial.json.backup",
                  tmp_path / ".proof.json.tmp", tmp_path / "proof.json.bak"]
    for f in lookalikes:
        f.write_text("keep me", encoding="utf-8")
    rc = main(["check", str(root / "fixture_repo" / "failing_release"),
               "--export-proof", str(tmp_path / "proof.json"), "--format", "json"])
    assert rc == 1
    capsys.readouterr()
    assert all(f.read_text(encoding="utf-8") == "keep me" for f in lookalikes)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(f.name for f in lookalikes)


@pytest.mark.parametrize("fixture, verdict, code", [("clean_release", "GO", 0)])
@pytest.mark.parametrize("suffix", [".json", ".rl"])
def test_strict_clean_go_exports_a_proof_that_reproduces_go(tmp_path: Path, capsys, fixture, verdict, code, suffix) -> None:
    root = Path(__file__).resolve().parents[1]
    policy = tmp_path / "strict.json"
    policy.write_text(json.dumps({"strict_evidence": True}), encoding="utf-8")
    out = tmp_path / f"proof{suffix}"
    assert main(["check", str(root / "fixture_repo" / fixture), "--policy", str(policy),
                 "--export-proof", str(out), "--format", "json"]) == code
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"] == verdict and report["strict_evidence"] is True
    assert out.is_file()
    # the exported proof, re-checked on its own, is still strict and still clean
    assert main(["check", str(out), "--policy", str(policy), "--format", "json"]) == code
    again = json.loads(capsys.readouterr().out)
    assert again["verdict"] == verdict
    assert again["not_checked"] == []


def test_strict_hold_proof_still_reproduces_hold(tmp_path: Path, capsys) -> None:
    root = Path(__file__).resolve().parents[1]
    policy = tmp_path / "strict.json"
    policy.write_text(json.dumps({"strict_evidence": True}), encoding="utf-8")
    out = tmp_path / "proof.rl"
    assert main(["check", str(root / "fixture_repo" / "hold_release"), "--policy", str(policy),
                 "--export-proof", str(out), "--format", "json"]) == 2
    capsys.readouterr()
    assert out.is_file()
    assert main(["check", str(out), "--policy", str(policy), "--format", "json"]) == 2
    assert json.loads(capsys.readouterr().out)["verdict"] == "HOLD"
