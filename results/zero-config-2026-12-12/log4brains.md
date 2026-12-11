## Release Check: 🟢 **GO** — `git-17e3202`

- **Backend:** `relate-sdk` · **Replay:** `False`
- **Graph digest:** `sha256:08f96f08271d3c41feb360c062b5d697e4492fb2252440bd8e8d4df4f0ae2179`
- **Signed receipt key:** `ed25519:607f7e1955ce2be6` (verifiable offline via `release-check verify` or `verify.html`)

### Evidence checked / not checked

Evidence checked: none

Evidence not checked:
- unwaived_blockers: UNKNOWN (no Finding nodes or SARIF supplied)
- artifact_provenance_drift: UNKNOWN (no Artifact with a recorded input digest (DERIVES_FROM input_sha256))
- stale_doc_claims: UNKNOWN (no DocClaim with documented target files and a verification time)
- superseded_references: UNKNOWN (no Decision nodes)
- untested_risk_surface: UNKNOWN (no TestSuite nodes with COVERS edges (no JUnit attached); 0 high-risk files with no JUnit attached)

Advisory: missing evidence does not change the verdict.

- **Blast radius:** 15 commits · 28 files · 0 symbols · 0 findings · 0 decisions · 0 doc claims · 0 test suites · 0 artifacts

| Check | Severity | Hits |
|---|---|---:|
| `unwaived_blockers` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `artifact_provenance_drift` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `stale_doc_claims` | `HOLD` | NOT CHECKED (UNKNOWN) |
| `superseded_references` | `HOLD` | NOT CHECKED (UNKNOWN) |
| `untested_risk_surface` | `HOLD` | NOT CHECKED (UNKNOWN); 0 high-risk files with no JUnit attached |
