## Release Check: 🟡 **HOLD** — `git-b3279ba`

- **Backend:** `relate-sdk` · **Replay:** `False`
- **Graph digest:** `sha256:fe4807619cd6777e75f9c5e5c90e43bc30b475bb189153bc175ad6460382e7a0`
- **Signed receipt key:** `ed25519:87f877907afe730c` (verifiable offline via `release-check verify` or `verify.html`)

### Evidence checked / not checked

Evidence checked:
- superseded_references: PASS

Evidence not checked:
- unwaived_blockers: UNKNOWN (no Finding nodes or SARIF supplied)
- artifact_provenance_drift: UNKNOWN (no Artifact with a recorded input digest (DERIVES_FROM input_sha256))
- stale_doc_claims: UNKNOWN (no DocClaim with documented target files and a verification time)
- untested_risk_surface: UNKNOWN (no TestSuite nodes with COVERS edges (no JUnit attached); 13 high-risk files with no JUnit attached)

Advisory: missing evidence does not change the verdict.

- **Blast radius:** 15 commits · 23 files · 0 symbols · 0 findings · 9 decisions · 2 doc claims · 0 test suites · 0 artifacts

| Check | Severity | Hits |
|---|---|---:|
| `unwaived_blockers` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `artifact_provenance_drift` | `NO_GO` | NOT CHECKED (UNKNOWN) |
| `stale_doc_claims` | `HOLD` | NOT CHECKED (UNKNOWN) |
| `superseded_references` | `HOLD` | ✅ 0 |
| `untested_risk_surface` | `HOLD` | NOT CHECKED (UNKNOWN); 13 high-risk files with no JUnit attached |
