## Release Check: 🟢 **GO** — `git-b384490`

- **Backend:** `relate-sdk` · **Replay:** `False`
- **Graph digest:** `sha256:c644845cfbf1af0782a1ede9725b847af461bfffd6f12cfe5d3c7b189226eddc`
- **Signed receipt key:** `ed25519:8b482d46dec2e390` (verifiable offline via `release-check verify` or `verify.html`)

### Evidence checked / not checked

Evidence checked:
- superseded_references: PASS

Evidence not checked:
- unwaived_blockers: UNKNOWN (no Finding nodes or SARIF supplied)
- artifact_provenance_drift: UNKNOWN (no Artifact with a recorded input digest (DERIVES_FROM input_sha256))
- stale_doc_claims: UNKNOWN (no DocClaim with documented target files and a verification time)
- untested_risk_surface: UNKNOWN (no TestSuite nodes with COVERS edges (no JUnit attached); 0 high-risk files with no JUnit attached)

Advisory: missing evidence does not change the verdict.

- **Blast radius:** 15 commits · 9 files · 0 symbols · 0 findings · 20 decisions · 0 doc claims · 0 test suites · 0 artifacts

| Check | Severity | Hits |
|---|---|---:|
| `unwaived_blockers` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `artifact_provenance_drift` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `stale_doc_claims` | `HOLD` | NOT CHECKED (UNKNOWN) |
| `superseded_references` | `HOLD` | ✅ 0 |
| `untested_risk_surface` | `HOLD` | NOT CHECKED (UNKNOWN); 0 high-risk files with no JUnit attached |
