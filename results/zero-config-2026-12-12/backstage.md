## Release Check: 🟡 **HOLD** — `git-4718c2ae`

- **Backend:** `relate-sdk` · **Replay:** `False`
- **Graph digest:** `sha256:53c4fb51c6a219d07d21e34abf3e8779e5d2d91f616973c6c5a9ee315837b83b`
- **Signed receipt key:** `ed25519:09da563ae7fba602` (verifiable offline via `release-check verify` or `verify.html`)

### Evidence checked / not checked

Evidence checked: none

Evidence not checked:
- unwaived_blockers: UNKNOWN (no Finding nodes or SARIF supplied)
- artifact_provenance_drift: UNKNOWN (no Artifact with a recorded input digest (DERIVES_FROM input_sha256))
- stale_doc_claims: UNKNOWN (no DocClaim with documented target files and a verification time)
- superseded_references: UNKNOWN (no Decision nodes)
- untested_risk_surface: UNKNOWN (no TestSuite nodes with COVERS edges (no JUnit attached); 9 high-risk files with no JUnit attached)

Advisory: missing evidence does not change the verdict.

- **Blast radius:** 15 commits · 24 files · 16 symbols · 0 findings · 0 decisions · 0 doc claims · 0 test suites · 0 artifacts

| Check | Severity | Hits |
|---|---|---:|
| `unwaived_blockers` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `artifact_provenance_drift` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `stale_doc_claims` | `HOLD` | NOT CHECKED (UNKNOWN) |
| `superseded_references` | `HOLD` | NOT CHECKED (UNKNOWN) |
| `untested_risk_surface` | `HOLD` | NOT CHECKED (UNKNOWN); 9 high-risk files with no JUnit attached |
