# Receipt signer trust demo

`DEMO-private-key.pem` is intentionally public demo material, not a secret. Never use it for production signing. `DEMO-public-key.pem` is the explicit, out-of-band trust anchor in this demonstration.

- `genuine.json`: the NO_GO verdict for `demo/failing_release.rl`, signed with the demo key.
- `tampered.json`: verdict edited to GO, not re-signed. Result: `invalid`.
- `forged.json`: verdict edited to GO and re-signed with a fresh key, copying the genuine signer label. Result: `valid_untrusted` (the signature is real, the signer is not the anchor).

Regenerate from the repository root (Python venv with the package on `PYTHONPATH`):

```console
PYTHONPATH=src python demo/receipts/generate.py
```

Exit codes: 0 valid_trusted, 1 invalid, 2 valid_untrusted. Real output, captured by running each command:

```console
> release-check verify demo/receipts/genuine.json --trusted-key demo/receipts/DEMO-public-key.pem
Attestation: valid_trusted
  Trust:     signature valid; payload hash matches; signer matches a trusted key
  Type:      release_verdict
  Signed by: release-check-DEMO
  Key ID:    ed25519:06ba1ac841aee27a
  Verdict:   NO_GO
Exit code: 0

> release-check verify demo/receipts/tampered.json --trusted-key demo/receipts/DEMO-public-key.pem
Attestation: invalid (payload hash mismatch: receipt says sha256:139b7cc6a4def930d6c6b43ee96085659d77187ce6572b86d394b68d5ada43e9, content hashes to sha256:5ce65c6fe6771c29e6970a3d6ef36f6debf4cc2e350257f8f577ec50fd7e923e)
Exit code: 1

> release-check verify demo/receipts/forged.json --trusted-key demo/receipts/DEMO-public-key.pem
Attestation: valid_untrusted
  Trust:     signature valid; payload hash matches; signer is NOT trusted (fingerprint does not match any trust anchor)
  Type:      release_verdict
  Signed by: release-check-DEMO
  Key ID:    ed25519:012bd80c053b88e6
  Verdict:   GO
Exit code: 2

> release-check verify demo/receipts/genuine.json
Attestation: valid_untrusted
  Trust:     signature valid; payload hash matches; signer is NOT trusted (no trust anchor provided)
  Type:      release_verdict
  Signed by: release-check-DEMO
  Key ID:    ed25519:06ba1ac841aee27a
  Verdict:   NO_GO
Exit code: 2
```

Without any trust anchor a cryptographically valid receipt reports `valid_untrusted`. An embedded public key or a copied `signed_by` label cannot establish signer trust. `--policy demo/receipts/demo-policy.json` supplies the same anchor through `trusted_signers`.
