# Release Check — Graph-Native Release Readiness on Relate by Neo4j

**Release Check** models a software release as a typed evidence-dependency graph inside an embedded **Relate by Neo4j** (`.rl`) graph database, answers six multi-hop release-readiness questions in **Cypher 25**, produces a deterministic **`GO` / `HOLD` / `NO_GO`** verdict with exact multi-hop evidence paths, and optionally signs an offline-verifiable Ed25519 receipt compatible with the open `portable-artifact-v1` envelope (`verify.html`).

Standalone Apache-2.0 package. Zero external service dependencies, zero cloud calls, zero private repository imports.

## Status (read first)

- **Every passing run so far used the built-in memory backend.** Against a real
  `relate-db 1.5.0` install, the package installs cleanly, but `Connection`
  exposes DB-API-style `execute()` / `cursor` rather than `.query()`, so
  `src/release_check/graph.py` currently crashes on `--backend relate` and needs
  porting to `execute()` / `cursor` (assigned in [`PROJECT_BRIEF.md`](PROJECT_BRIEF.md)).
  The `relate` CLI flags also remain unconfirmed.
- **The memory backend reimplements the six queries in Python.** It follows the
  `queries/*.cypher` files, and once the `relate-db 1.5.0` port lands, the next
  gate is diffing both backends' reports on all fixtures to verify identical
  rows, columns, and paths.
- **Receipts cross-verify in `verify.html`**: `tests/test_release_check.py`
  checks a signed receipt (valid) and a tampered one (rejected) through the
  page's own script under Node. This repo does not vendor `verify.html`; set
  `RELEASE_CHECK_VERIFY_HTML` to a copy to run that test.

## Why a Graph (and Why Relate)?

Release readiness fails at the **joins**, not inside any single file:
- A critical review finding was waived by Decision D-01, **but Decision D-02 superseded D-01** — is the finding still waived?
- A release note claims *"Rate limiting rejects >100 req/min"*, **but `src/auth/rate_limit.py` was modified in commit `c4` after the doc was last verified** — is the doc stale?
- A high-risk payment module changed in this release — **is it covered by a passing test suite**?
- A packaged build artifact derives from `src/crypto.py`, **whose SHA-256 changed after the artifact was built** — is the artifact drifted?

A single embedded Relate `.rl` file stores the whole release topology (`Release`, `Commit`, `File`, `Symbol`, `DocClaim`, `TestSuite`, `Finding`, `Decision`, `Artifact`) and answers all six questions through readable, auditable Cypher queries under `queries/`.

## Six Cypher 25 Decision Queries

| Query | File | Verdict Impact | Multi-Hop Pattern |
|---|---|---|---|
| Unwaived Blockers | `queries/unwaived_blockers.cypher` | `NO_GO` | `Release -> Commit -> File <- Finding` with no active (unsuperseded) `Decision -[:WAIVES]-> Finding` |
| Artifact Provenance Drift | `queries/artifact_provenance_drift.cypher` | `NO_GO` | `Release -[:BUILDS]-> Artifact -[:DERIVES_FROM]-> File` where `input_sha256 <> file.sha256` |
| Stale Doc Claims | `queries/stale_doc_claims.cypher` | `HOLD` | Active `DocClaim -[:DOCUMENTS]-> File <-[:TOUCHES]- Commit <-[:INCLUDES]- Release` modified after verification |
| Superseded References | `queries/superseded_references.cypher` | `HOLD` | Active `DocClaim -[:REFERENCES]-> old:Decision <-[:SUPERSEDES]- newer:Decision` |
| Untested Risk Surface | `queries/untested_risk_surface.cypher` | `HOLD` | High-risk `File` touched by `Release` with no passing `TestSuite -[:COVERS]-> File` |
| Blast Radius Summary | `queries/blast_radius_summary.cypher` | Context | Counts of commits, files, symbols, doc claims, findings, tests, and artifacts reachable from `Release` |

## Quickstart

```bash
pip install -e ".[dev]"
# Optional: enable native Relate by Neo4j .rl storage
pip install relate-db

# Run against the failing starter fixture (exits 3 = NO_GO)
release-check check fixture_repo/failing_release --out report.json --sign receipt.json

# Deterministic replay (byte-identical report without network or live clock)
release-check check fixture_repo/failing_release --replay --out replay.json

# Run against the clean starter fixture (exits 0 = GO)
release-check check fixture_repo/clean_release --out clean-report.json

# Verify a signed receipt offline (exits 0 = VALID, 1 = INVALID)
release-check verify receipt.json

# Export idempotent Cypher 25 seed script for Relate CLI (`relate --database demo.rl`)
release-check check fixture_repo/failing_release --cypher-out demo.cypher
```

## Relate Backends

`Release Check` supports three execution modes via `--backend`:
- `auto` (default): uses native `relate-db` Python SDK (`.rl` file) if installed, falls back to the `relate` CLI binary on `PATH` if present, and otherwise uses the built-in pure-Python deterministic graph engine (ensuring zero-install cold-machine execution and `--replay` reproducibility).
- `relate`: requires native `relate-db` or the `relate` CLI binary against a real `.rl` file.
- `memory`: forces the deterministic pure-Python in-process graph engine (used automatically by `--replay`).

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | `GO` (all release checks clear) or `verify` returned `VALID` |
| `2` | `HOLD` (no blockers/drift, but stale docs, superseded references, or untested high-risk files) |
| `3` | `NO_GO` (unwaived critical/high finding or artifact provenance drift) |
| `1` | Usage error or `verify` returned `INVALID` |

## Offline Receipt Verification

Signed receipts follow the open `attestation_version: 1` (`portable_artifact`) Ed25519 envelope specification: canonical sorted compact UTF-8 JSON, `sha256:` payload hash, protected header, and `ed25519:<16-hex>` key fingerprint. Every signed receipt verifies both with `release-check verify receipt.json` and by dragging it directly onto a standalone browser `verify.html`.

## Project Brief & Team Coordination

See [`PROJECT_BRIEF.md`](PROJECT_BRIEF.md) for the shared project description, ownership boundaries (75/25 split), frozen `release-manifest.json` / `report.json` contracts, `relate-db 1.5.0` port assignment, milestone schedule, and cold-machine judge smoke checklist.
