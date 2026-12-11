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
