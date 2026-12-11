## Release Check: 🟡 **HOLD** — `git-b4f25a7`

- **Backend:** `relate-sdk` · **Replay:** `False`
- **Graph digest:** `sha256:32d5f8459804b8f22e3504e440caa54be28dfebe74b5fb96001cb772398861b2`
- **Signed receipt key:** `ed25519:212e54bfb96e167d` (verifiable offline via `release-check verify` or `verify.html`)

### Evidence checked / not checked

Evidence checked:
- superseded_references: PASS

Evidence not checked:
- unwaived_blockers: UNKNOWN (no Finding nodes or SARIF supplied)
- artifact_provenance_drift: UNKNOWN (no Artifact with a recorded input digest (DERIVES_FROM input_sha256))
- stale_doc_claims: UNKNOWN (no DocClaim with documented target files and a verification time)
- untested_risk_surface: UNKNOWN (no TestSuite nodes with COVERS edges (no JUnit attached); 340 high-risk files with no JUnit attached)

Advisory: missing evidence does not change the verdict.

- **Blast radius:** 15 commits · 380 files · 93 symbols · 0 findings · 17 decisions · 0 doc claims · 0 test suites · 0 artifacts

| Check | Severity | Hits |
|---|---|---:|
| `unwaived_blockers` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `artifact_provenance_drift` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `stale_doc_claims` | `HOLD` | NOT CHECKED (UNKNOWN) |
| `superseded_references` | `HOLD` | ✅ 0 |
| `untested_risk_surface` | `HOLD` | NOT CHECKED (UNKNOWN); 340 high-risk files with no JUnit attached |
