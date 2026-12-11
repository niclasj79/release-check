"""Exercise the judge harness's failure detection without requiring Relate."""
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest


@pytest.fixture
def judge():
    spec = importlib.util.spec_from_file_location(
        "judge_demo", Path(__file__).resolve().parents[1] / "judge_demo.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("fault", [None, "exit", "verdict", "json", "backend", "mutation", "missing", "timeout"])
def test_judge_detects_verdict_and_rollback_failures(judge, tmp_path, monkeypatch, capsys, fault):
    demo = tmp_path / "demo"
    demo.mkdir()
    for name in ("failing", "hold", "clean"):
        (demo / f"{name}_release.rl").write_bytes(b"committed graph")
    if fault == "missing":
        (demo / "hold_release.rl").unlink()

    def fake_run(args, **kwargs):
        command, target = args[3], Path(args[4])
        code, verdict = {
            "failing_release.rl": (3, "NO_GO"),
            "hold_release.rl": (2, "HOLD"),
            "clean_release.rl": (0, "GO"),
        }[target.name]
        payload = {"verdict": verdict, "backend": "relate-sdk"}
        if command == "what-if":
            assert args[-2:] == ["--revoke-decision", "D-03"]
            code = 3
            payload = {"verdict_before": "GO", "verdict_after": "NO_GO", "backend": "relate-sdk"}
            if fault == "mutation":
                target.write_bytes(b"unexpected persistent mutation")
        if target.name == "hold_release.rl":
            if fault == "timeout":
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            if fault == "exit":
                code = 1
            if fault == "verdict":
                payload["verdict"] = "GO"
            if fault == "backend":
                payload["backend"] = "memory"
            if fault == "json":
                return subprocess.CompletedProcess(args, code, "not JSON", "")
        return subprocess.CompletedProcess(args, code, json.dumps(payload), "")

    monkeypatch.setattr(judge.subprocess, "run", fake_run)
    assert judge.main(tmp_path) == (0 if fault is None else 1)
    output = capsys.readouterr().out
    assert f"Judge demo: {'PASS' if fault is None else 'FAIL'}" in output
    if fault == "missing":
        assert "missing input:" in output
    if fault == "mutation":
        assert "| rollback SHA-256 | FAIL |" in output
