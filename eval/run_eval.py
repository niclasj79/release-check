"""Run every paired scenario, compare to the pre-registered manifest and the flat baseline.

Usage (from the repository root, with the project venv's python):
    python eval/run_eval.py            # prints the table
    python eval/run_eval.py --write    # also rewrites EVAL.md
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))

import flat_baseline  # noqa: E402
import scenario_lib as lib  # noqa: E402

MANIFEST = ROOT / "tests" / "scenarios" / "manifest.json"
GOOD = {"GO", "valid_trusted"}


def load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _hazards(report: dict[str, Any]) -> dict[str, int]:
    return {k: v["count"] for k, v in report["checks"].items() if v["count"]}


def _check_expectations(exp: dict[str, Any], report: dict[str, Any], rc: int) -> list[str]:
    problems: list[str] = []
    if report["verdict"] != exp["expected_verdict"]:
        problems.append(f"verdict {report['verdict']} != {exp['expected_verdict']}")
    if rc != exp["expected_exit"]:
        problems.append(f"exit {rc} != {exp['expected_exit']}")
    if _hazards(report) != exp["expected_hazards"]:
        problems.append(f"hazards {_hazards(report)} != {exp['expected_hazards']}")
    if sorted(report["not_checked"]) != sorted(exp["expected_not_checked"]):
        problems.append(f"not_checked {report['not_checked']} != {exp['expected_not_checked']}")
    sup = report["checks"]["superseded_references"]
    if "expected_hold_classes" in exp:
        got = sorted(h["classification"] for h in sup["hits"])
        if got != sorted(exp["expected_hold_classes"]):
            problems.append(f"hold classes {got} != {exp['expected_hold_classes']}")
    if "expected_review_classes" in exp:
        got = sorted(h["classification"] for h in sup["review_candidates"])
        if got != sorted(exp["expected_review_classes"]):
            problems.append(f"review classes {got} != {exp['expected_review_classes']}")
    if "expected_label" in exp:
        label = report["checks"]["untested_risk_surface"].get("count_label", "")
        if exp["expected_label"] not in label:
            problems.append(f"label {label!r} lacks {exp['expected_label']!r}")
    return problems


def run_all(workroot: Path, *, parity: bool = True) -> dict[str, dict[str, Any]]:
    manifest = load_manifest()
    results: dict[str, dict[str, Any]] = {}
    for name, exp in manifest["scenarios"].items():
        if name in lib.RECEIPT_SCENARIOS:
            continue
        built = lib.build(name, workroot / name)
        rc, report = lib.run_check(built)
        flat = flat_baseline.flat_check(built.repo, built.sarif, built.junit, built.policy)
        row = {
            "verdict": report["verdict"], "exit": rc, "backend": report["backend"],
            "hazards": _hazards(report), "problems": _check_expectations(exp, report, rc),
            "baseline": flat["verdict"], "baseline_failed": flat["failed_checks"],
            "expected": exp["expected_verdict"],
        }
        if parity:
            rrc, rep = lib.run_check(built, ["--replay"])
            row["replay_verdict"], row["replay_exit"] = rep["verdict"], rrc
            row["replay_summary_equal"] = rep["summary"] == report["summary"]
        results[name] = row

    rec = lib.build_receipts(workroot / "receipts")
    for name, key in zip(lib.RECEIPT_SCENARIOS, ("genuine", "tampered", "forged")):
        exp = manifest["scenarios"][name]
        rc, out, _ = lib.run_cli(["verify", str(rec[key]), "--trusted-key", rec["anchor"]])
        status = out.splitlines()[0].replace("Attestation:", "").strip().split(" ")[0] if out else ""
        flat = flat_baseline.flat_receipt(rec[key])
        problems = []
        if status != exp["expected_verdict"]:
            problems.append(f"status {status} != {exp['expected_verdict']}")
        if rc != exp["expected_exit"]:
            problems.append(f"exit {rc} != {exp['expected_exit']}")
        results[name] = {"verdict": status, "exit": rc, "backend": "verify", "hazards": {},
                         "problems": problems, "baseline": flat["verdict"],
                         "baseline_failed": flat["failed_checks"], "expected": exp["expected_verdict"]}
    return results


def baseline_correct(row: dict[str, Any]) -> bool:
    return (row["baseline"] == "PASS") == (row["expected"] in GOOD)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def render(results: dict[str, dict[str, Any]]) -> str:
    manifest = load_manifest()
    pairs = manifest["pairs"]
    pair_of: dict[str, list[str]] = {}
    for p in pairs:
        for side in (p["a"], p["b"]):
            pair_of.setdefault(side, []).append(p["id"].split("-")[0])
    commit = _git("rev-parse", "--short", "HEAD")
    dirty = bool(_git("status", "--porcelain", "--", ":!EVAL.md"))
    lines = [
        "# Release Check scenario evaluation",
        "",
        "Generated by `eval/run_eval.py`; every cell below comes from that run. Do not edit by hand.",
        "",
        f"- Command: `python eval/run_eval.py --write` (from the repository root, project venv python)",
        f"- Commit: `{commit}`" + (" plus uncommitted working-tree changes" if dirty else ""),
        "- Expectations: `tests/scenarios/manifest.json`, written before the first run; asserted by `tests/test_scenarios.py`",
        "- Release Check side: the real CLI (`release-check check <repo> --from-git --policy ... --sarif ... --junit ...` and `release-check verify --trusted-key`), default backend",
        "- Baseline side: `eval/flat_baseline.py`, the per-tool view without joins (rules in its docstring). It reports PASS or FAIL only; it has no HOLD/NO_GO split, so the baseline counts as correct when PASS/FAIL agrees with whether the expected verdict is GO.",
        "",
        "## Pairs",
        "",
        "| Pair | One-fact difference | A | B | Release Check separates A from B | Baseline correct on A, B |",
        "|---|---|---|---|---|---|",
    ]
    wrong_pairs: list[str] = []
    for p in pairs:
        a, b = results[p["a"]], results[p["b"]]
        sep = "yes" if (a["verdict"], a["exit"]) != (b["verdict"], b["exit"]) else "no"
        ba, bb = baseline_correct(a), baseline_correct(b)
        if not (ba and bb):
            wrong_pairs.append(p["id"])
        lines.append(f"| {p['id']} | {p['fact']} | {p['a']} | {p['b']} | {sep} | "
                     f"{'right' if ba else 'WRONG'}, {'right' if bb else 'WRONG'} |")
    lines += ["", "## Scenarios", "",
              "| Scenario | Pair | Expected | Release Check (verdict, exit) | Matches expectation | Baseline | Baseline correct |",
              "|---|---|---|---|---|---|---|"]
    for name, r in results.items():
        lines.append(f"| {name} | {', '.join(pair_of.get(name, []))} | {r['expected']} | {r['verdict']} (exit {r['exit']}) | "
                     f"{'yes' if not r['problems'] else 'NO: ' + '; '.join(r['problems'])} | {r['baseline']} | "
                     f"{'yes' if baseline_correct(r) else 'NO'} |")
    n_ok = sum(not r["problems"] for r in results.values())
    wrong = [n for n, r in results.items() if not baseline_correct(r)]
    parity = [n for n, r in results.items() if "replay_verdict" in r]
    par_ok = [n for n in parity if results[n]["replay_verdict"] == results[n]["verdict"]
              and results[n]["replay_exit"] == results[n]["exit"] and results[n]["replay_summary_equal"]]
    lines += [
        "", "## Summary", "",
        f"- Pairs: {len(pairs)}; scenarios: {len(results)}",
        f"- Release Check matched the pre-registered expectation (verdict, exit, hazard counts, evidence labels) on {n_ok} of {len(results)} scenarios",
        f"- Pairs where Release Check gives different verdicts for A and B: "
        f"{sum((results[p['a']]['verdict'], results[p['a']]['exit']) != (results[p['b']]['verdict'], results[p['b']]['exit']) for p in pairs)} of {len(pairs)}",
        f"- Baseline wrong on {len(wrong)} of {len(results)} scenarios: {', '.join(wrong) if wrong else 'none'}",
        f"- Pairs with at least one baseline error: {len(wrong_pairs)} of {len(pairs)}"
        + (f" ({', '.join(wrong_pairs)})" if wrong_pairs else ""),
        f"- Baseline right on: {', '.join(n for n in results if baseline_correct(results[n]))}",
        f"- Replay (memory) backend parity on the {len(parity)} check scenarios: {len(par_ok)} identical (verdict, exit, hazard counts)"
        + ("" if len(par_ok) == len(parity) else f"; differing: {', '.join(n for n in parity if n not in par_ok)}"),
        "",
        "## Baseline failure detail",
        "",
    ]
    for name, r in results.items():
        if r["baseline_failed"]:
            lines.append(f"- {name}: " + "; ".join(r["baseline_failed"]))
    lines += ["", "## Notes", ""]
    lines += [f"- Manifest correction: {c}" for c in manifest.get("_corrections", [])]
    lines += [
              "- Where the expected verdict is GO the baseline is right by silence: it has no rule that could fire, so agreement there says little. The informative rows are the ones with a hazard that needs a join.",
              "- The receipt pairs use a NO_GO release signed by a throwaway key; the trust anchor is that key's fingerprint, passed to `--trusted-key`.",
              "- The baseline's receipt check is signature validity only, because a flat view has no trust-anchor concept.",
              "- Both sides read the same SARIF through Release Check's importer, so findings are identical on each side.",
              ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="rewrite EVAL.md")
    ap.add_argument("--no-parity", action="store_true")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="rc-eval-") as tmp:
        results = run_all(Path(tmp), parity=not args.no_parity)
    text = render(results)
    print(text)
    if args.write:
        (ROOT / "EVAL.md").write_text(text, encoding="utf-8", newline="\n")
    return 0 if all(not r["problems"] for r in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
