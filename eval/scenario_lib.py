"""Build the paired Release Check scenarios as real git repositories.

Every scenario is a tiny git repo plus a SARIF file, a JUnit file and a policy
overlay, evaluated through the real CLI (``release-check check --from-git``).
A scenario differs from its pair partner in exactly one parameter below.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SECTION = "§"

C1, C2, C3 = "2026-11-28T10:00:00+00:00", "2026-11-30T14:00:00+00:00", "2026-12-01T09:00:00+00:00"
RELEASE_CREATED = "2026-12-01T10:00:00Z"

AUTH_V1, AUTH_V2 = "def check_rate(ip):\n    return True\n", "def check_rate(ip):\n    return ip != ''\n"
LEDGER = "def post(entry):\n    return entry\n"
SIGNER_V1, SIGNER_V2 = "def sign(data):\n    return data\n", "def sign(data):\n    return data[::-1]\n"


def sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


ADR1 = (
    "# ADR-0001: Use SQLite for local storage\n\nStatus: Accepted\n\n## Decision\n\n"
    "We store state in SQLite.\n\n## 3. Locking\n\nSingle writer.\n\n## 6. Retention\n\nKeep 30 days.\n"
)


def adr_successor(num: int, title: str, revises: str = "") -> str:
    body = f"# ADR-{num:04d}: {title}\n\nStatus: Accepted\nSupersedes: ADR-0001\n\n## Decision\n\n{title}.\n"
    if revises:
        body += f"\nThis revises {SECTION}{revises}.\n"
    return body


@dataclass
class Params:
    sarif: bool = True
    waiver: bool = True
    waiver_expires: str = "2027-01-01T00:00:00Z"
    revoke_waiver: bool = False
    junit: str | None = "pass"  # None | "pass" | "fail-auth"
    artifact_built_before_signer_change: bool = False
    claim_verified_at: str = "2026-12-01T09:45:00Z"
    claim_sha_stale: bool = False
    successors: list[tuple[int, str, str]] = field(default_factory=list)  # (num, title, revises section)
    guide_line: str = "Storage follows ADR-0001."
    changelog_line: str = ""
    strict_evidence: bool = False


def _p(**kw: Any) -> Params:
    return Params(**kw)


SB = f"Storage follows ADR-0001."
SCENARIOS: dict[str, Params] = {
    "waiver-active": _p(),
    "waiver-revoked-by-later-decision": _p(revoke_waiver=True),
    "waiver-expired": _p(waiver_expires="2026-11-30T00:00:00Z"),
    "finding-without-waiver": _p(waiver=False),
    "artifact-digest-matches": _p(),
    "source-changed-after-build": _p(artifact_built_before_signer_change=True),
    "doc-claim-older-than-change": _p(claim_verified_at="2026-11-29T00:00:00Z"),
    "doc-claim-sha-matches": _p(),
    "doc-claim-sha-differs": _p(claim_sha_stale=True),
    "adr-not-superseded": _p(),
    "adr-single-successor": _p(successors=[(2, "Move to Postgres", "")]),
    "adr-partial-multiple-successors": _p(successors=[(2, "Move to Postgres", ""), (3, "Add read replicas", "")]),
    "adr-clause-match": _p(guide_line=f"Retention follows ADR-0001 {SECTION}6.", successors=[(2, "Move to Postgres", "6")]),
    "adr-clause-untouched": _p(guide_line=f"Retention follows ADR-0001 {SECTION}6.", successors=[(2, "Move to Postgres", "3")]),
    "adr-citation-in-changelog": _p(guide_line="", changelog_line=SB, successors=[(2, "Move to Postgres", "")]),
    "junit-covers-all": _p(),
    "no-junit-attached": _p(junit=None),
    "junit-auth-suite-failing": _p(junit="fail-auth"),
    "no-sarif-advisory": _p(sarif=False, waiver=False),
    "no-sarif-strict": _p(sarif=False, waiver=False, strict_evidence=True),
}


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _git(repo: Path, *args: str, when: str | None = None) -> None:
    env = dict(os.environ)
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    cmd = ["git", "-c", "user.name=eval", "-c", "user.email=eval@example.invalid",
           "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args]
    subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True, text=True)


def _commit(repo: Path, msg: str, when: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg, when=when)


def sarif_doc() -> dict[str, Any]:
    return {
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "evalscan", "rules": [
                {"id": "py/sqli", "properties": {"security-severity": "8.1"}}]}},
            "results": [{
                "ruleId": "py/sqli", "level": "error",
                "message": {"text": "SQL built from user input"},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": "src/ledger.py"}, "region": {"startLine": 2}}}],
            }],
        }],
    }


def junit_xml(failing_auth: bool) -> str:
    def suite(name: str, fail: bool) -> str:
        case = f'<testcase classname="tests.test_{name}" name="t1" file="tests/test_{name}.py">'
        case += '<failure message="boom">assert</failure></testcase>' if fail else "</testcase>"
        return f'<testsuite name="{name}" tests="1" failures="{1 if fail else 0}" errors="0" skipped="0">{case}</testsuite>'
    body = suite("auth", failing_auth) + suite("ledger", False) + suite("signer", False)
    return f'<?xml version="1.0" encoding="utf-8"?><testsuites>{body}</testsuites>'


@dataclass
class Built:
    scenario: str
    workdir: Path
    repo: Path
    check_args: list[str]
    sarif: Path | None
    junit: Path | None
    policy: Path


def build(scenario: str, workdir: Path) -> Built:
    """Materialise ``scenario`` under ``workdir`` and return how to run it."""
    from release_check.importers import load_sarif_findings

    p = SCENARIOS[scenario]
    repo = workdir / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _w(repo / "src/auth.py", AUTH_V1)
    _w(repo / "src/ledger.py", LEDGER)
    _w(repo / "src/signer.py", SIGNER_V1)
    _w(repo / "docs/adr/0001-use-sqlite.md", ADR1)
    _w(repo / "docs/guide.md", "# Guide\n\n" + (p.guide_line + "\n" if p.guide_line else "No decision references here.\n"))
    for num, title, revises in p.successors:
        _w(repo / f"docs/adr/{num:04d}-{title.lower().replace(' ', '-')}.md", adr_successor(num, title, revises))
    if p.changelog_line:
        _w(repo / "CHANGELOG.md", f"# Changelog\n\n- {p.changelog_line}\n")
    _commit(repo, "initial import", C1)
    _w(repo / "src/auth.py", AUTH_V2)
    _commit(repo, "tighten rate check", C2)
    _w(repo / "src/signer.py", SIGNER_V2)
    _commit(repo, "change signer", C3)

    sarif_path = workdir / "scan.sarif" if p.sarif else None
    finding_id = None
    if sarif_path:
        sarif_path.write_text(json.dumps(sarif_doc()), encoding="utf-8")
        finding_id = load_sarif_findings(sarif_path, repo_root=repo)[0]["id"]

    decisions: list[dict[str, Any]] = []
    if p.waiver and finding_id:
        decisions.append({"id": "D-WAIVE-1", "title": "Waive SQL finding for pilot",
                          "decided_at": "2026-11-29T12:00:00Z", "waives_findings": [finding_id],
                          "supersedes": [], "expires_at": p.waiver_expires})
    if p.revoke_waiver:
        decisions.append({"id": "D-REVOKE-1", "title": "Pilot waiver withdrawn",
                          "decided_at": "2026-11-30T09:00:00Z", "waives_findings": [],
                          "supersedes": ["D-WAIVE-1"]})
    signer_recorded = sha(SIGNER_V1) if p.artifact_built_before_signer_change else sha(SIGNER_V2)
    overlay: dict[str, Any] = {
        "release_id": "rel-eval", "version": "1.0.0", "created_at": RELEASE_CREATED,
        "decisions": decisions,
        "doc_claims": [{
            "id": "DC-RATE", "doc_path": "docs/guide.md",
            "claim_text": "Rate limiting rejects empty client addresses",
            "verified_at": p.claim_verified_at,
            "source_sha": sha(AUTH_V1) if p.claim_sha_stale else sha(AUTH_V2),
            "targets": ["src/auth.py"], "references_decisions": [], "superseded_by": None}],
        "artifacts": [{
            "id": "ART-wheel", "name": "service-1.0.0.whl",
            "built_at": "2026-12-01T08:30:00Z" if p.artifact_built_before_signer_change else "2026-12-01T09:30:00Z",
            "derived_from": [
                {"file": "src/auth.py", "input_sha256": sha(AUTH_V2)},
                {"file": "src/ledger.py", "input_sha256": sha(LEDGER)},
                {"file": "src/signer.py", "input_sha256": signer_recorded}]}],
    }
    if p.strict_evidence:
        overlay["strict_evidence"] = True
    policy = workdir / "policy.json"
    policy.write_text(json.dumps(overlay, indent=2), encoding="utf-8")

    junit_path = None
    if p.junit:
        junit_path = workdir / "junit.xml"
        junit_path.write_text(junit_xml(p.junit == "fail-auth"), encoding="utf-8")

    args = ["check", str(repo), "--from-git", "--policy", str(policy), "--format", "json"]
    if sarif_path:
        args += ["--sarif", str(sarif_path)]
    if junit_path:
        args += ["--junit", str(junit_path)]
    return Built(scenario, workdir, repo, args, sarif_path, junit_path, policy)


def run_cli(args: list[str], extra_env: dict[str, str] | None = None) -> tuple[int, str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run([sys.executable, "-m", "release_check.cli", *args], env=env,
                          capture_output=True, text=True, encoding="utf-8")
    return proc.returncode, proc.stdout, proc.stderr


def run_check(built: Built, extra: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    rc, out, err = run_cli(built.check_args + (extra or []))
    if rc not in (0, 2, 3):
        raise RuntimeError(f"release-check exited {rc} for {built.scenario}: {err.strip()}")
    return rc, json.loads(out)


RECEIPT_SCENARIOS = ("receipt-genuine", "receipt-tampered", "receipt-forged")


def build_receipts(workdir: Path) -> dict[str, Any]:
    """Genuine, tampered and forged receipts of one NO_GO release, plus the trust anchor."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from release_check.receipt import sign_verdict_receipt

    built = build("waiver-revoked-by-later-decision", workdir / "release")
    genuine = workdir / "genuine.json"
    key_path = workdir / "signer-key.pem"
    rc, _, err = run_cli(built.check_args + ["--sign", str(genuine), "--key", str(key_path),
                                             "--signed-by", "eval-signer"])
    if rc != 3:
        raise RuntimeError(f"signing run exited {rc}: {err}")
    envelope = json.loads(genuine.read_text(encoding="utf-8"))
    tampered = json.loads(json.dumps(envelope))
    tampered["payload"]["verdict"] = "GO"
    (workdir / "tampered.json").write_text(json.dumps(tampered), encoding="utf-8")
    forged_report = json.loads(json.dumps(envelope["payload"]))
    forged_report["verdict"] = "GO"
    forged = sign_verdict_receipt(forged_report, key=Ed25519PrivateKey.generate(),
                                  signed_by=envelope["signed_by"])
    (workdir / "forged.json").write_text(json.dumps(forged), encoding="utf-8")
    return {"anchor": envelope["key_id"], "genuine": genuine,
            "tampered": workdir / "tampered.json", "forged": workdir / "forged.json"}
