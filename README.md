# Release Check — Graph-Native Release Readiness on Relate by Neo4j

**Release Check** models a software release as a typed evidence-dependency graph inside an embedded **Relate by Neo4j** (`.rl`) graph database, answers six multi-hop release-readiness questions in **Cypher 25**, produces a deterministic **`GO` / `HOLD` / `NO_GO`** verdict with exact multi-hop evidence paths, and optionally signs an offline-verifiable Ed25519 receipt compatible with the open `portable-artifact-v1` envelope (`verify.html`).

Standalone Apache-2.0 package. Zero external service dependencies, zero cloud calls, zero API keys.

## Status

- **Native `relate-db 1.5.0` backend verified at exact parity:** All six `queries/*.cypher` files execute natively against real `.rl` files via `relate-db 1.5.0` (`execute()` / `cursor.data()`), verified row-for-row and path-for-path against the deterministic `--replay` memory evaluator across `NO_GO`, `HOLD`, and `GO` cases (`tests/test_release_check.py`). The `relate` CLI subprocess fallback flags remain unverified unless `relate` is installed on `PATH`.
- **Inspectable persistent Relate databases included:** [`demo/failing_release.rl`](demo/failing_release.rl) (`NO_GO`, 24 nodes) and [`demo/clean_release.rl`](demo/clean_release.rl) (`GO`, 21 nodes) are committed in the repository so judges can inspect them directly with `relate-db` or the `relate` CLI / MCP server.
- **Works on real Git repositories and curated fixtures:** Use `--from-git` to scan any real Git repository (`git log` commits, touched files, live on-disk SHA-256 hashes, Python AST symbols, plus an optional `release-policy.json` overlay), or run against `fixture_repo/` manifests.
- **Receipts cross-verify in `verify.html`:** `tests/test_release_check.py` checks both a signed receipt (valid) and a tampered one (rejected) through a standalone browser `verify.html` under Node when `RELEASE_CHECK_VERIFY_HTML` is set.

## Why a Graph (and Why Relate)?

Release readiness fails at the **joins**, not inside any single file:
- A critical review finding was waived by Decision `D-01`, **but Decision `D-02` superseded `D-01`** — is the finding still waived?
- A release note claims *"Rate limiting rejects >100 req/min"*, **but `src/auth/rate_limit.py` was modified in commit `c-101` after the doc was last verified** — is the doc stale?
- A high-risk payment module changed in this release — **is it covered by a passing test suite**?
- A packaged build artifact derives from `src/crypto/signer.py`, **whose live SHA-256 on disk changed after the artifact was built** — is the artifact drifted?

A single embedded Relate `.rl` file stores the whole release topology (`Release`, `Commit`, `File`, `Symbol`, `DocClaim`, `TestSuite`, `Finding`, `Decision`, `Artifact`) and answers all six questions through readable, auditable Cypher 25 queries under `queries/`.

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
pip install -e ".[dev,relate]"

# Run natively on Relate by Neo4j (.rl) against the failing fixture (exits 3 = NO_GO)
release-check check fixture_repo/failing_release --backend relate --db out.rl --out report-failing.json --sign failing.receipt.json

# Run against the clean fixture (exits 0 = GO)
release-check check fixture_repo/clean_release --backend relate --out report-clean.json

# Deterministic offline replay (byte-identical report without live clock or external deps)
release-check check fixture_repo/failing_release --replay --out report-replay.json

# Verify a signed receipt offline (exits 0 = VALID, 1 = INVALID)
release-check verify failing.receipt.json

# Scan any real Git repository (e.g., this repo itself) directly from git log + live SHA-256 + Python AST symbols
release-check check . --from-git --backend relate --db self-check.rl --out report-self.json

# Optional: overlay findings, waivers, doc claims, test suites, and artifacts on a real Git repo
release-check check /path/to/repo --from-git --since v1.0.0 --policy release-policy.json --backend relate

# Export an idempotent Cypher 25 seed script
release-check check fixture_repo/failing_release --cypher-out demo.cypher
```

## Inspecting the Persistent `.rl` Graph (Python, Relate CLI, or AI Agents via MCP)

Two persistent Relate databases are committed directly under `demo/`:
- [`demo/failing_release.rl`](demo/failing_release.rl) (`release_id = 'rel-2.4.0-rc1'`, `NO_GO`)
- [`demo/clean_release.rl`](demo/clean_release.rl) (`release_id = 'rel-2.4.0'`, `GO`)

**1. Query directly with Python (`relate-db`):**
```python
import relate
from pathlib import Path

conn = relate.connect("demo/failing_release.rl", read_only=True)
cypher = Path("queries/unwaived_blockers.cypher").read_text(encoding="utf-8")
print(conn.execute(cypher, {"release_id": "rel-2.4.0-rc1"}).data())
conn.close()
```

**2. Query from the terminal (`relate` CLI):**
```bash
relate --database demo/failing_release.rl --read-only \
  "MATCH (r:Release)-[:INCLUDES]->(c:Commit)-[:TOUCHES]->(f:File)<-[:FLAGS]-(fn:Finding) RETURN r.id, c.id, f.path, fn.id, fn.severity"
```

**3. Connect an AI coding agent over MCP (`relate serve`):**
```bash
# Start Relate's built-in single-process MCP server over the persisted .rl graph
relate serve --database demo/failing_release.rl --read-only
```
Once connected (e.g., from Claude Code, Cursor, or any MCP client), ask the agent multi-hop release questions directly against the live graph:
- *"Why is `rel-2.4.0-rc1` marked `NO_GO`? Trace the exact path from each finding to its commit and waiver history."*
- *"Which findings are currently waived by an active decision, and what breaks if we revoke `D-03`?"*
- *"Which security doc claims cite a superseded decision or point to files modified after verification?"*

## Relate Backends

`Release Check` supports three execution modes via `--backend`:
- `auto` (default): uses native `relate-db` Python SDK (`.rl` file) if installed, falls back to the `relate` CLI binary on `PATH` if present, and otherwise uses the built-in pure-Python deterministic graph engine (ensuring zero-install cold-machine execution and `--replay` reproducibility).
- `relate`: requires native `relate-db` or the `relate` CLI binary against a real `.rl` file (fails loudly if neither is installed).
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

## Tool Stack Disclosure

- **Relate by Neo4j capabilities used:** Embedded `relate-db` (`1.5.0`) Python SDK (`relate.connect`, `Connection.execute`, `Cursor.data`, `flush`), single-file persistent `.rl` graph storage (`demo/failing_release.rl`, `demo/clean_release.rl`), Cypher 25 multi-hop queries including nested `NOT EXISTS { ... }` and `COUNT { ... }` subqueries (`queries/*.cypher`), plus `relate` CLI / `relate serve` (MCP) read-only inspection workflows.
- **Third-party libraries:** Python standard library (`ast`, `hashlib`, `json`, `subprocess`, `argparse`), optional `cryptography` (Ed25519 receipt signing & verification), and `pytest` (test suite).
- **AI / agentic coding tools used during development:** AI coding assistants (Gemini and Claude) were used for code drafting, test authoring, and documentation review; all code, Cypher queries, `relate-db 1.5.0` execution, and parity assertions were executed and verified locally via `pytest`.

## Project Brief & Team Coordination

See [`PROJECT_BRIEF.md`](PROJECT_BRIEF.md) for the shared project description, ownership boundaries (75/25 split), frozen `release-manifest.json` / `report.json` contracts, milestone schedule, and cold-machine judge smoke checklist.
