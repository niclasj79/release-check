"""Receipt integrity is independent of trust in the signer identity."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key

from release_check.cli import main
from release_check.receipt import (
    canonical_json_bytes,
    key_fingerprint,
    sign_verdict_receipt,
    trusted_key_fingerprints,
    verify_verdict_receipt,
)


@pytest.fixture
def signed_receipt(tmp_path):
    key = Ed25519PrivateKey.generate()
    envelope = sign_verdict_receipt({"verdict": "NO_GO"}, key=key, signed_by="demo-ci")
    receipt = tmp_path / "signed.json"
    receipt.write_text(json.dumps(envelope), encoding="utf-8")
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    pem_path = tmp_path / "trusted-public.pem"
    pem_path.write_text(public_pem, encoding="ascii")
    return key, envelope, receipt, public_pem, pem_path


def test_fingerprint_uses_existing_raw_key_algorithm(signed_receipt):
    key, envelope, *_ = signed_receipt
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    expected = "ed25519:" + hashlib.sha256(raw).hexdigest()[:16]
    assert key_fingerprint(key.public_key()) == envelope["key_id"] == expected


def test_no_anchor_is_cryptographically_valid_but_untrusted(signed_receipt):
    _, envelope, *_ = signed_receipt
    result = verify_verdict_receipt(envelope)
    assert result["status"] == "valid_untrusted"
    assert result["valid"] is True
    assert result["trusted"] is False
    assert "no trust anchor provided" in result["reason"]


@pytest.mark.parametrize("anchor_form", ["fingerprint", "pem_text", "pem_path"])
def test_matching_anchor_trusts_signer(signed_receipt, anchor_form):
    _, envelope, _, pem_text, pem_path = signed_receipt
    anchor = {"fingerprint": envelope["key_id"], "pem_text": pem_text, "pem_path": pem_path}[anchor_form]
    result = verify_verdict_receipt(envelope, trusted_keys=[anchor])
    assert result["status"] == "valid_trusted"
    assert result["valid"] is result["trusted"] is True
    assert result["verdict"] == "NO_GO"


def test_forgery_with_same_signer_label_and_fresh_key_is_untrusted(signed_receipt):
    _, envelope, *_ = signed_receipt
    forged_payload = copy.deepcopy(envelope["payload"])
    forged_payload["verdict"] = "GO"
    forged = sign_verdict_receipt(forged_payload, signed_by=envelope["signed_by"])
    assert forged["key_id"] != envelope["key_id"]
    result = verify_verdict_receipt(forged, trusted_keys=[envelope["key_id"]])
    assert result["status"] == "valid_untrusted"
    assert result["valid"] is True
    assert result["trusted"] is False
    assert "does not match any trust anchor" in result["reason"]


@pytest.mark.parametrize("tamper", ["payload", "signature", "header", "key_id"])
def test_integrity_failure_is_invalid_even_with_matching_anchor(signed_receipt, tamper):
    _, envelope, *_ = signed_receipt
    modified = copy.deepcopy(envelope)
    if tamper == "payload":
        modified["payload"]["verdict"] = "GO"
    elif tamper == "signature":
        signature = bytearray(base64.b64decode(modified["signature"]))
        signature[-1] ^= 1
        modified["signature"] = base64.b64encode(signature).decode("ascii")
    elif tamper == "header":
        modified["signed_by"] = "different-ci"
    else:
        modified["key_id"] = "ed25519:0000000000000000"
    result = verify_verdict_receipt(modified, trusted_keys=[envelope["key_id"]])
    assert result["status"] == "invalid"
    assert result["valid"] is result["trusted"] is False


@pytest.mark.parametrize("envelope", [None, [], {}, {"attestation_version": 999}])
def test_malformed_receipt_always_has_invalid_state(envelope):
    assert verify_verdict_receipt(envelope)["status"] == "invalid"


@pytest.mark.parametrize("anchor_form", ["fingerprint", "pem_text", "pem_path"])
def test_cli_accepts_repeatable_anchors(signed_receipt, capsys, anchor_form):
    _, envelope, receipt, pem_text, pem_path = signed_receipt
    anchor = {"fingerprint": envelope["key_id"], "pem_text": pem_text, "pem_path": str(pem_path)}[anchor_form]
    other = key_fingerprint(Ed25519PrivateKey.generate().public_key())
    assert main(["verify", str(receipt), "--trusted-key", other, "--trusted-key", anchor]) == 0
    assert "Attestation: valid_trusted" in capsys.readouterr().out


def test_cli_no_anchor_and_forgery_have_distinct_nonzero_exit(signed_receipt, capsys):
    _, envelope, receipt, *_ = signed_receipt
    assert main(["verify", str(receipt)]) == 2
    output = capsys.readouterr().out
    assert "valid_untrusted" in output and "no trust anchor provided" in output
    forged = sign_verdict_receipt({"verdict": "GO"}, signed_by=envelope["signed_by"])
    receipt.write_text(json.dumps(forged), encoding="utf-8")
    assert main(["verify", str(receipt), "--trusted-key", envelope["key_id"]]) == 2
    assert "valid_untrusted" in capsys.readouterr().out


def test_cli_tampered_receipt_exits_invalid(signed_receipt, capsys):
    _, envelope, receipt, *_ = signed_receipt
    envelope["payload"]["verdict"] = "GO"
    receipt.write_text(json.dumps(envelope), encoding="utf-8")
    assert main(["verify", str(receipt), "--trusted-key", envelope["key_id"]]) == 1
    assert "Attestation: invalid (payload hash mismatch" in capsys.readouterr().out


@pytest.mark.parametrize("with_cli_anchor", [False, True])
def test_cli_policy_signers_and_explicit_keys_are_combined(signed_receipt, tmp_path, with_cli_anchor):
    _, envelope, receipt, *_ = signed_receipt
    policy = tmp_path / "policy.json"
    signers = [envelope["key_id"]] if not with_cli_anchor else []
    policy.write_text(json.dumps({"trusted_signers": signers}), encoding="utf-8")
    args = ["verify", str(receipt), "--policy", str(policy)]
    if with_cli_anchor:
        args += ["--trusted-key", envelope["key_id"]]
    assert main(args) == 0


def test_empty_or_nonmatching_policy_does_not_trust_receipt(signed_receipt, tmp_path):
    _, _, receipt, *_ = signed_receipt
    policy = tmp_path / "policy.json"
    for signers in ([], [key_fingerprint(Ed25519PrivateKey.generate().public_key())]):
        policy.write_text(json.dumps({"trusted_signers": signers}), encoding="utf-8")
        assert main(["verify", str(receipt), "--policy", str(policy)]) == 2


@pytest.mark.parametrize("policy_content", [
    "not json", "[]", "{}", '{"trusted_signers": null}',
    '{"trusted_signers": "ed25519:0000000000000000"}',
    '{"trusted_signers": [123]}', '{"trusted_signers": ["not-a-fingerprint"]}',
])
def test_bad_policy_is_loud_input_error(signed_receipt, tmp_path, capsys, policy_content):
    _, _, receipt, *_ = signed_receipt
    policy = tmp_path / "policy.json"
    policy.write_text(policy_content, encoding="utf-8")
    assert main(["verify", str(receipt), "--policy", str(policy)]) == 1
    assert "error:" in capsys.readouterr().err


def test_missing_anchor_or_policy_is_loud_input_error(signed_receipt, tmp_path, capsys):
    _, _, receipt, *_ = signed_receipt
    for option in ("--trusted-key", "--policy"):
        assert main(["verify", str(receipt), option, str(tmp_path / "missing.pem")]) == 1
        assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize("anchor", ["ed25519:bad", "", 42, "-----BEGIN PUBLIC KEY-----\ninvalid\n-----END PUBLIC KEY-----"])
def test_bad_anchor_is_rejected(anchor):
    with pytest.raises(ValueError):
        trusted_key_fingerprints([anchor])


def test_non_ed25519_pem_is_rejected():
    public_pem = generate_private_key(public_exponent=65537, key_size=2048).public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    with pytest.raises(ValueError, match="Ed25519 public key"):
        trusted_key_fingerprints([public_pem])


def test_old_envelope_format_still_verifies_without_migration():
    fixtures = Path(__file__).parent / "fixtures"
    for filename in ("legacy_portable_artifact.receipt.json", "tldrg_render_trace.receipt.json"):
        envelope = json.loads((fixtures / filename).read_text(encoding="utf-8"))
        assert verify_verdict_receipt(envelope)["status"] == "valid_untrusted"
        assert verify_verdict_receipt(envelope, trusted_keys=[envelope["key_id"]])["status"] == "valid_trusted"


def test_help_documents_verification_exit_codes(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["verify", "--help"])
    assert exc.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "0 = valid_trusted" in help_text
    assert "1 = invalid" in help_text
    assert "2 = valid_untrusted" in help_text


def test_trust_does_not_change_receipt_contents(signed_receipt):
    _, envelope, *_ = signed_receipt
    before = canonical_json_bytes(envelope)
    verify_verdict_receipt(envelope, trusted_keys=[envelope["key_id"]])
    assert canonical_json_bytes(envelope) == before


def test_demo_receipts_show_all_states_and_use_the_public_demo_key():
    demo = Path(__file__).resolve().parents[1] / "demo" / "receipts"
    anchors = [demo / "DEMO-public-key.pem"]
    expected = {"genuine.json": "valid_trusted", "tampered.json": "invalid", "forged.json": "valid_untrusted"}
    for name, status in expected.items():
        envelope = json.loads((demo / name).read_text(encoding="utf-8"))
        assert verify_verdict_receipt(envelope, trusted_keys=anchors)["status"] == status


def test_demo_genuine_receipt_matches_failing_database():
    pytest.importorskip("relate")
    from release_check.graph import ReleaseGraph
    from release_check.verdict import evaluate_release

    root = Path(__file__).resolve().parents[1]
    envelope = json.loads((root / "demo" / "receipts" / "genuine.json").read_text(encoding="utf-8"))
    graph = ReleaseGraph.from_relate_db(root / "demo" / "failing_release.rl")
    report = evaluate_release(graph, replay=True)
    for field in ("release_id", "graph_digest", "summary", "verdict"):
        assert envelope["payload"][field] == report[field]


def test_demo_generator_reproduces_all_three_states(tmp_path):
    pytest.importorskip("relate")
    import os, shutil, subprocess, sys

    root = Path(__file__).resolve().parents[1]
    dest = tmp_path / "demo" / "receipts"
    dest.mkdir(parents=True)
    shutil.copy(root / "demo" / "receipts" / "generate.py", dest / "generate.py")
    shutil.copy(root / "demo" / "failing_release.rl", tmp_path / "demo" / "failing_release.rl")
    env = dict(os.environ, PYTHONPATH=str(root / "src"))
    subprocess.run([sys.executable, str(dest / "generate.py")], check=True, env=env, cwd=tmp_path)
    anchors = [dest / "DEMO-public-key.pem"]
    expected = {"genuine.json": "valid_trusted", "tampered.json": "invalid", "forged.json": "valid_untrusted"}
    for name, status in expected.items():
        envelope = json.loads((dest / name).read_text(encoding="utf-8"))
        assert verify_verdict_receipt(envelope, trusted_keys=anchors)["status"] == status


def test_browser_side_checker_agrees_on_committed_demo_receipts():
    import shutil, subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run([node, str(root / "demo" / "receipts" / "check-demo.cjs")], capture_output=True, text=True, cwd=root, check=True).stdout
    assert "genuine.json: valid_trusted" in out
    assert "tampered.json: invalid" in out
    assert "forged.json: valid_untrusted" in out
