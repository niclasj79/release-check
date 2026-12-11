"""Regenerate the trust demo from the real read-only failing_release.rl database.

Run from the repository root with PYTHONPATH=src using the project environment:
    python demo/receipts/generate.py

All private keys here are deliberately public DEMO material. Never use them
for production signing or trust them outside this demonstration.
"""
from __future__ import annotations

import copy
import io
import json
import shlex
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from release_check.cli import main
from release_check.graph import ReleaseGraph
from release_check.receipt import load_or_create_key, sign_verdict_receipt
from release_check.verdict import evaluate_release


ROOT = Path(__file__).resolve().parents[2]
DEST = Path(__file__).resolve().parent


def write_json(name, value):
    (DEST / name).write_text(json.dumps(value, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def generate():
    database = ROOT / "demo" / "failing_release.rl"
    report = evaluate_release(
        ReleaseGraph.from_relate_db(database), read_only_db=database, backend="relate"
    )
    if report["verdict"] != "NO_GO":
        raise RuntimeError(f"Expected a failing demo release; got {report['verdict']}")
    key = load_or_create_key(DEST / "DEMO-private-key.pem")
    (DEST / "DEMO-public-key.pem").write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ))
    genuine = sign_verdict_receipt(report, key=key, signed_by="release-check-DEMO")
    write_json("genuine.json", genuine)
    tampered = copy.deepcopy(genuine)
    tampered["payload"]["verdict"] = "GO"
    write_json("tampered.json", tampered)
    forged = sign_verdict_receipt(tampered["payload"], signed_by=genuine["signed_by"])
    write_json("forged.json", forged)
    write_json("demo-policy.json", {"trusted_signers": [genuine["key_id"]]})

    sections = [
        "# Receipt signer trust demo\n\n"
        "DEMO-private-key.pem is intentionally public demo material, not a secret. "
        "Never use this key for production signing. DEMO-public-key.pem is the "
        "out-of-band trust anchor used below.\n\n"
        "The genuine receipt signs the report evaluated directly from demo/failing_release.rl. "
        "The tampered receipt changes its verdict without signing again. The forged receipt "
        "changes the verdict and signs with a fresh key, while copying the genuine signer label.\n\n"
        "Regenerate from the repository root with `python demo/receipts/generate.py` "
        "using the project environment and `PYTHONPATH=src`. The commands below were "
        "executed through release_check.cli.main; outputs and exit codes were captured directly.\n"
    ]
    for filename, expected_exit in (("genuine.json", 0), ("tampered.json", 1), ("forged.json", 2)):
        args = ["verify", f"demo/receipts/{filename}", "--trusted-key", "demo/receipts/DEMO-public-key.pem"]
        # Absolute paths allow regeneration from any working directory; display
        # the equivalent repository-root command in the transcript.
        execution_args = ["verify", str(DEST / filename), "--trusted-key", str(DEST / "DEMO-public-key.pem")]
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            exit_code = main(execution_args)
        if exit_code != expected_exit:
            raise RuntimeError(f"Demo verification failed: {filename}: {exit_code}: {output.getvalue()}")
        command = "release-check " + shlex.join(args)
        sections.append(f"\n```console\n$ {command}\n{output.getvalue()}Exit code: {exit_code}\n```\n")
    sections.append(
        "\nUse the fingerprint in demo-policy.json with `--trusted-key`, or use "
        "`--policy demo/receipts/demo-policy.json`. Both anchors can be combined. "
        "Without an anchor, a cryptographically valid receipt reports valid_untrusted. "
        "An embedded key or a copied signed_by label cannot establish signer trust.\n"
    )
    (DEST / "README.md").write_text("".join(sections), encoding="utf-8")


if __name__ == "__main__":
    generate()
