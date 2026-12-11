"""Paired scenarios: every expected verdict is asserted against the real CLI."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "src"))

import run_eval  # noqa: E402

MANIFEST = run_eval.load_manifest()


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return run_eval.run_all(tmp_path_factory.mktemp("scenarios"), parity=True)


def test_manifest_shape():
    assert len(MANIFEST["pairs"]) >= 14
    named = {s for p in MANIFEST["pairs"] for s in (p["a"], p["b"])}
    assert named == set(MANIFEST["scenarios"])


@pytest.mark.parametrize("name", sorted(MANIFEST["scenarios"]))
def test_expected_verdict(results, name):
    assert results[name]["problems"] == []


@pytest.mark.parametrize("pair", MANIFEST["pairs"], ids=lambda p: p["id"])
def test_pair_differs_in_outcome(results, pair):
    a, b = results[pair["a"]], results[pair["b"]]
    assert (a["verdict"], a["exit"]) != (b["verdict"], b["exit"])


def test_replay_backend_agrees(results):
    for name, row in results.items():
        if "replay_verdict" in row:
            assert (row["replay_verdict"], row["replay_exit"]) == (row["verdict"], row["exit"]), name
            assert row["replay_summary_equal"], name


def test_strict_evidence_run_through_cli_with_no_sarif(results):
    assert results["no-sarif-advisory"]["verdict"] == "GO"
    assert results["no-sarif-strict"]["verdict"] == "HOLD"


def test_flat_baseline_misses_join_hazards(results):
    # Recorded behaviour of the flat view, not a tuning target: it has no history or joins.
    for name in ("waiver-revoked-by-later-decision", "waiver-expired", "doc-claim-older-than-change",
                 "adr-single-successor", "no-junit-attached", "receipt-forged"):
        assert results[name]["baseline"] == "PASS", name
    for name in ("finding-without-waiver", "source-changed-after-build", "junit-auth-suite-failing"):
        assert results[name]["baseline"] == "FAIL", name


def test_eval_md_matches_a_fresh_render(results):
    text = (ROOT / "EVAL.md").read_text(encoding="utf-8")
    for name, row in results.items():
        assert f"| {name} |" in text
        assert f"| {row['verdict']} (exit {row['exit']}) |" in text
