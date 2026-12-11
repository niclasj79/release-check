"""Standalone Apache-2.0 Ed25519 receipt signer and verifier.

Implements the open ``attestation_version: 1`` envelope format with zero private
dependencies so Release Check receipts verify offline both via
``release-check verify`` and via any standalone browser ``verify.html``.

Release Check signs its verdicts as ``payload_type: "release_verdict"``. The
envelope is shared with TLDR-G: TLDR-G's verifier checks these receipts
unchanged, and this verifier checks the integrity of TLDR-G's envelopes
(``render_trace`` and the rest). The signature and payload-hash checks never
depend on the payload type. Receipts signed before 2026-12-07 carry
``"portable_artifact"`` and still verify.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ATTESTATION_VERSION = 1
PAYLOAD_TYPE = "release_verdict"

_PROTECTED_FIELDS: tuple[str, ...] = (
    "attestation_version",
    "payload_type",
    "payload_hash",
    "signed_at",
    "signed_by",
    "key_id",
    "public_key",
)

_REQUIRED_FIELDS: tuple[str, ...] = (
    "payload",
    "payload_hash",
    "payload_type",
    "signed_at",
    "signed_by",
    "key_id",
    "public_key",
    "signature",
)

# Small-order and non-canonical Ed25519 encodings (sign bit masked)
_SMALL_ORDER_ENCODINGS: frozenset[bytes] = frozenset(
    bytes.fromhex(h)
    for h in (
        "0000000000000000000000000000000000000000000000000000000000000000",
        "0100000000000000000000000000000000000000000000000000000000000000",
        "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
        "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
        "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
        "edffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
        "eeffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
    )
)
_ED25519_P = 2**255 - 19


def canonical_json_bytes(obj: Any) -> bytes:
    """Deterministic compact UTF-8 JSON with sorted keys (non-finite refused)."""
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def payload_hash_hex(payload: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def _public_raw(public_key: Any) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def key_fingerprint(public_key: Any) -> str:
    """Existing key ID: ed25519: + first 16 lowercase SHA-256 hex digits of raw key."""
    return "ed25519:" + hashlib.sha256(_public_raw(public_key)).hexdigest()[:16]


def trusted_key_fingerprints(anchors: Iterable[str | Path]) -> set[str]:
    """Resolve explicit fingerprints, public PEM strings, or public PEM paths.

    Trust anchors must come from the caller, never from the receipt. Invalid or
    missing anchors raise an error instead of silently disabling trust checks.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if isinstance(anchors, (str, Path)):
        raise ValueError("trusted keys must be a collection of fingerprints or public PEMs")
    fingerprints: set[str] = set()
    for anchor in anchors:
        if not isinstance(anchor, (str, Path)):
            raise ValueError("each trusted key must be a fingerprint or public PEM")
        value = str(anchor).strip()
        if re.fullmatch(r"ed25519:[0-9a-f]{16}", value):
            fingerprints.add(value)
            continue
        if value.lower().startswith("ed25519:"):
            raise ValueError(f"malformed trusted signer fingerprint: {value!r}")
        if not value:
            raise ValueError("trusted key cannot be empty")
        pem = value.encode("utf-8") if value.startswith("-----BEGIN ") else Path(value).read_bytes()
        try:
            public_key = serialization.load_pem_public_key(pem)
        except (ValueError, TypeError) as exc:
            raise ValueError("trusted key must be an Ed25519 public key PEM") from exc
        if not isinstance(public_key, Ed25519PublicKey):
            raise ValueError("trusted key must be an Ed25519 public key PEM")
        fingerprints.add(key_fingerprint(public_key))
    return fingerprints


def load_or_create_key(key_path: str | Path | None = None) -> Any:
    """Load an Ed25519 private key PEM or generate an ephemeral/persisted one."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if key_path is None:
        return Ed25519PrivateKey.generate()
    path = Path(key_path)
    if path.is_file():
        return serialization.load_pem_private_key(path.read_bytes(), password=None)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    return key


def sign_verdict_receipt(
    report: dict[str, Any],
    *,
    key: Any = None,
    key_path: str | Path | None = None,
    signed_by: str | None = None,
    signed_at: str | None = None,
) -> dict[str, Any]:
    """Wrap a Release Check verdict report in an Ed25519 signed envelope."""
    signing_key = key if key is not None else load_or_create_key(key_path)
    pub = signing_key.public_key()
    fp = key_fingerprint(pub)
    signer = signed_by.strip() if isinstance(signed_by, str) and signed_by.strip() else fp
    if "ed25519:" in signer.lower() and signer != fp:
        raise ValueError(
            f"signed_by {signer!r} claims an ed25519 fingerprint different from signing key {fp!r}"
        )

    envelope: dict[str, Any] = {
        "attestation_version": ATTESTATION_VERSION,
        "payload_type": PAYLOAD_TYPE,
        "payload_hash": payload_hash_hex(report),
        "signed_at": signed_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "signed_by": signer,
        "key_id": fp,
        "public_key": base64.b64encode(_public_raw(pub)).decode("ascii"),
    }
    header = {k: envelope[k] for k in _PROTECTED_FIELDS}
    sig = signing_key.sign(canonical_json_bytes(header))
    envelope["payload"] = report
    envelope["signature"] = base64.b64encode(sig).decode("ascii")
    return envelope


def _degenerate_point_reason(point: bytes) -> str | None:
    if len(point) != 32:
        return "malformed key or signature encoding"
    masked = point[:31] + bytes([point[31] & 0x7F])
    if masked in _SMALL_ORDER_ENCODINGS:
        return "degenerate (small-order) key or signature point"
    y = int.from_bytes(masked, "little")
    if y >= _ED25519_P:
        return "degenerate (non-canonical) key or signature point"
    return None


def verify_verdict_receipt(
    envelope: Any, *, trusted_keys: Iterable[str | Path] = ()
) -> dict[str, Any]:
    """Verify integrity and signer trust offline.

    ``status`` is valid_trusted, valid_untrusted, or invalid. The legacy
    ``valid`` field continues to mean cryptographic validity only; callers
    making a trust decision must require ``status == 'valid_trusted'``.
    """
    fingerprints = trusted_key_fingerprints(trusted_keys)
    result = _verify_receipt_integrity(envelope)
    trusted = result["valid"] and result.get("key_id") in fingerprints
    result["trusted"] = bool(trusted)
    result["status"] = "invalid"
    if result["valid"]:
        result["status"] = "valid_trusted" if trusted else "valid_untrusted"
        if trusted:
            result["reason"] += "; signer matches a trusted key"
        elif fingerprints:
            result["reason"] += "; signer is NOT trusted (fingerprint does not match any trust anchor)"
        else:
            result["reason"] += "; signer is NOT trusted (no trust anchor provided)"
    return result


def _verify_receipt_integrity(envelope: Any) -> dict[str, Any]:
    """Check the unchanged attestation envelope independently of trust policy."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not isinstance(envelope, dict):
        return {"valid": False, "reason": "receipt must be a JSON object"}
    ver = envelope.get("attestation_version")
    if type(ver) is not int or ver != ATTESTATION_VERSION:
        return {"valid": False, "reason": f"unsupported attestation_version: {ver!r}"}
    missing = [k for k in _REQUIRED_FIELDS if k not in envelope]
    if missing:
        return {"valid": False, "reason": f"missing envelope fields: {', '.join(missing)}"}

    try:
        recomputed = payload_hash_hex(envelope["payload"])
    except (TypeError, ValueError) as exc:
        return {"valid": False, "reason": f"payload cannot be canonicalized: {exc}"}
    if recomputed != envelope["payload_hash"]:
        return {
            "valid": False,
            "reason": (
                f"payload hash mismatch: receipt says {envelope['payload_hash']}, "
                f"content hashes to {recomputed}"
            ),
        }

    try:
        pub_raw = base64.b64decode(envelope["public_key"], validate=True)
        sig_raw = base64.b64decode(envelope["signature"], validate=True)
    except Exception:
        return {"valid": False, "reason": "malformed key or signature encoding"}
    if len(pub_raw) != 32 or len(sig_raw) != 64:
        return {"valid": False, "reason": "malformed key or signature encoding"}

    bad_key = _degenerate_point_reason(pub_raw)
    if bad_key:
        return {"valid": False, "reason": bad_key}
    bad_r = _degenerate_point_reason(sig_raw[:32])
    if bad_r:
        return {"valid": False, "reason": bad_r}

    fp = "ed25519:" + hashlib.sha256(pub_raw).hexdigest()[:16]
    if fp != envelope["key_id"]:
        return {"valid": False, "reason": "key_id does not match embedded public key"}

    signed_by = envelope.get("signed_by")
    if isinstance(signed_by, str) and "ed25519:" in signed_by.lower() and signed_by != fp:
        return {
            "valid": False,
            "reason": f"signer mismatch: signed_by {signed_by!r} does not match key_id {fp!r}",
        }

    header = {k: envelope[k] for k in _PROTECTED_FIELDS}
    try:
        pub_key = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub_key.verify(sig_raw, canonical_json_bytes(header))
    except InvalidSignature:
        return {"valid": False, "reason": "signature verification FAILED — header or signature tampered"}
    except Exception as exc:
        return {"valid": False, "reason": f"signature verification error: {exc}"}

    return {
        "valid": True,
        "reason": "signature valid; payload hash matches",
        "payload_type": envelope.get("payload_type"),
        "key_id": fp,
        "signed_by": signed_by,
        "signed_at": envelope.get("signed_at"),
        "verdict": envelope["payload"].get("verdict") if isinstance(envelope["payload"], dict) else None,
    }
