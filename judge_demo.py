"""Run the committed judge demo after pip install -e ".[relate,sign]".

Non-zero exit codes from `check` are working verdicts, not errors:
HOLD exits 2 and NO_GO exits 3; GO exits 0. This script exits 0 only
when every expected verdict and the rollback SHA-256 check pass.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys


def run_case(
    root: Path,
    target: Path,
    command: str,
    expected_code: int,
    expected_fields: dict[str, str],
    *options: str,
) -> tuple[bool, str]:
    try:
        if not target.is_file():
            raise FileNotFoundError(f"missing input: {target}")
        result = subprocess.run(
            [sys.executable, "-m", "release_check.cli", command, str(target),
             "--backend", "relate", "--format", "json", *options],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        try:
            payload = json.loads(result.stdout)
        except ValueError as exc:
            return False, (
                f"exit={result.returncode}; invalid JSON: {exc}; "
                f"stdout={result.stdout.strip()}; stderr={result.stderr.strip()}"
            )
        if not isinstance(payload, dict):
            raise ValueError("CLI output must be a JSON object")
        expected = {**expected_fields, "backend": "relate-sdk"}
        passed = result.returncode == expected_code and all(
            payload.get(key) == value for key, value in expected.items()
        )
        actual = ", ".join(f"{key}={payload.get(key)!r}" for key in expected)
        detail = f"exit={result.returncode} (expected {expected_code}); {actual}"
        if not passed:
            detail += f"; expected {expected!r}; stderr={result.stderr.strip()}"
        return passed, detail
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"


def main(root: Path | None = None) -> int:
    root = Path(__file__).resolve().parent if root is None else root.resolve()
    rows: list[tuple[str, bool, str]] = []
    for fixture, code, verdict in (
        ("failing_release.rl", 3, "NO_GO"),
        ("hold_release.rl", 2, "HOLD"),
        ("clean_release.rl", 0, "GO"),
    ):
        passed, detail = run_case(
            root, root / "demo" / fixture, "check", code, {"verdict": verdict}
        )
        rows.append((f"check {fixture}", passed, detail))

    clean = root / "demo" / "clean_release.rl"
    try:
        before = hashlib.sha256(clean.read_bytes()).hexdigest()
        passed, detail = run_case(
            root, clean, "what-if", 3,
            {"verdict_before": "GO", "verdict_after": "NO_GO"},
            "--revoke-decision", "D-03",
        )
        rows.append(("what-if revoke D-03", passed, detail))
        after = hashlib.sha256(clean.read_bytes()).hexdigest()
        rows.append(("rollback SHA-256", before == after,
                     f"before={before}; after={after}"))
    except OSError as exc:
        # A missing/unreadable file must never count as a successful rollback.
        if not any(name == "what-if revoke D-03" for name, _, _ in rows):
            rows.append(("what-if revoke D-03", False, str(exc)))
        rows.append(("rollback SHA-256", False, str(exc)))

    print("Non-zero check exits are verdicts: HOLD=2, NO_GO=3; GO=0.")
    print("| Check | Result | Observed |")
    print("| --- | --- | --- |")
    for name, passed, detail in rows:
        safe_detail = detail.replace("|", "\\|").replace("\r", " ").replace("\n", " ")
        print(f"| {name} | {'PASS' if passed else 'FAIL'} | {safe_detail} |")
    passed = all(result for _, result, _ in rows)
    print(f"Judge demo: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
