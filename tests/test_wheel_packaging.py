"""Regression test ensuring built wheels bundle all Cypher queries under release_check/queries/."""
from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

from release_check.graph import QUERY_ORDER, default_queries_dir, load_query_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_default_queries_dir_loads_all_six_queries() -> None:
    qdir = default_queries_dir()
    assert qdir.is_dir()
    manifest = load_query_manifest()
    assert [row["name"] for row in manifest] == list(QUERY_ORDER)
    assert all(row["cypher"].strip() for row in manifest)


def test_built_wheel_includes_all_cypher_queries(tmp_path: Path) -> None:
    wheel_dir = tmp_path / "wheels"
    wheel_dir.mkdir()
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--wheel-dir",
            str(wheel_dir),
            str(REPO_ROOT),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"pip wheel failed:\n{proc.stdout}\n{proc.stderr}"
    wheels = list(wheel_dir.glob("release_check-*.whl"))
    assert len(wheels) == 1
    with zipfile.ZipFile(wheels[0]) as zf:
        bundled = {name for name in zf.namelist() if name.startswith("release_check/queries/") and name.endswith(".cypher")}
    expected = {f"release_check/queries/{name}.cypher" for name in QUERY_ORDER}
    assert bundled == expected
