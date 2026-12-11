"""Flat per-tool checklist: what a CI dashboard shows when nothing is joined.

Rules (fixed before the first run, not tuned afterwards):
  * SARIF: a high/critical finding counts as waived if ANY decision in the
    policy lists its id under waives_findings. No decision history, no expiry.
  * JUnit: FAIL if any attached suite failed. No JUnit attached shows nothing,
    so nothing fails. No mapping from suites to files.
  * Artifact digests: compared only when the policy carries an artifact list.
  * No doc claims, no ADR relations.
  * Receipts: signature validity only (no trust anchor concept).
The SARIF is read with Release Check's own importer so both sides see the
same findings; only what is done with them differs.
"""
from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def _file_digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def flat_check(repo: Path, sarif: Path | None, junit: Path | None, policy: Path | None) -> dict[str, Any]:
    from release_check.importers import load_sarif_findings

    overlay = json.loads(policy.read_text(encoding="utf-8")) if policy else {}
    failed: list[str] = []

    waived_ids = {fid for d in overlay.get("decisions", []) for fid in d.get("waives_findings", [])}
    if sarif:
        for f in load_sarif_findings(sarif, repo_root=repo):
            if f["severity"] in ("critical", "high") and f["id"] not in waived_ids:
                failed.append(f"sarif: unwaived {f['severity']} finding on {f['target_file']}")

    if junit:
        root = ET.parse(junit).getroot()
        for el in root.iter("testsuite"):
            if int(el.attrib.get("failures", 0)) or int(el.attrib.get("errors", 0)):
                failed.append(f"junit: suite {el.attrib.get('name')} failed")

    for art in overlay.get("artifacts", []):
        for dep in art.get("derived_from", []):
            target = repo / dep["file"]
            if target.is_file() and _file_digest(target) != dep["input_sha256"]:
                failed.append(f"digest: {art['id']} input {dep['file']} differs from disk")

    return {"verdict": "FAIL" if failed else "PASS", "failed_checks": failed}


def flat_receipt(receipt: Path) -> dict[str, Any]:
    from release_check.receipt import verify_verdict_receipt

    result = verify_verdict_receipt(json.loads(receipt.read_text(encoding="utf-8")))
    ok = bool(result["valid"])
    return {"verdict": "PASS" if ok else "FAIL",
            "failed_checks": [] if ok else [f"signature: {result['reason']}"]}
