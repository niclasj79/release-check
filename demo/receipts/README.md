# Receipt signer trust demo

DEMO-private-key.pem is intentionally public demo material, not a secret. Never use this key for production signing. DEMO-public-key.pem is the out-of-band trust anchor used below.

The genuine receipt signs the report evaluated directly from demo/failing_release.rl. The tampered receipt changes its verdict without signing again. The forged receipt changes the verdict and signs with a fresh key, while copying the genuine signer label.

Regenerate from the repository root with `python demo/receipts/generate.py` using the project environment and `PYTHONPATH=src`. The commands below were executed through release_check.cli.main; outputs and exit codes were captured directly.

```console
$ release-check verify demo/receipts/genuine.json --trusted-key demo/receipts/DEMO-public-key.pem
Attestation: valid_trusted
  Trust:     signature valid; payload hash matches; signer matches a trusted key
  Type:      release_verdict
  Signed by: release-check-DEMO
  Key ID:    ed25519:06ba1ac841aee27a
  Verdict:   NO_GO
Exit code: 0
```

```console
$ release-check verify demo/receipts/tampered.json --trusted-key demo/receipts/DEMO-public-key.pem
Attestation: invalid (payload hash mismatch: receipt says sha256:b923a8d81a5326f3e0054bba7bd8c078829fb57b4713d9f2c3e5147b37e7f9d7, content hashes to sha256:648cea987ce624fe045cf258f6686f63f7156cdd1c29f0d58c0651bfd9230591)
Exit code: 1
```

```console
$ release-check verify demo/receipts/forged.json --trusted-key demo/receipts/DEMO-public-key.pem
Attestation: valid_untrusted
  Trust:     signature valid; payload hash matches; signer is NOT trusted (fingerprint does not match any trust anchor)
  Type:      release_verdict
  Signed by: release-check-DEMO
  Key ID:    ed25519:cd4b271207292d5b
  Verdict:   GO
Exit code: 2
```

Use the fingerprint in demo-policy.json with `--trusted-key`, or use `--policy demo/receipts/demo-policy.json`. Both anchors can be combined. Without an anchor, a cryptographically valid receipt reports valid_untrusted. An embedded key or a copied signed_by label cannot establish signer trust.
