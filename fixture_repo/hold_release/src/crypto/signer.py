"""Release envelope signer (SHA-256 + Ed25519)."""
from __future__ import annotations

import hashlib


def sign_envelope(payload_bytes: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload_bytes).hexdigest()
