# Release Check — Graph-Native Release Readiness on Relate by Neo4j

**Release Check** models a software release as a typed evidence-dependency graph inside an embedded **Relate by Neo4j** (`.rl`) graph database, evaluates six multi-hop **Cypher 25** decision queries, simulates **counterfactual what-if scenarios** via Relate transactions, traces causal entity lineage, compares releases, signs offline-verifiable Ed25519 receipts (`attestation_version: 1`), and renders every multi-hop chain inside a single-file offline browser inspector ([`viewer/index.html`](viewer/index.html)).

Standalone Apache-2.0 package. Zero external service dependencies, zero cloud calls, zero LLM in the verdict path, zero API keys.

---

## 60-Second Judge Walkthrough

### 1. Instant Visual Inspection (Zero Install — Opens Directly from `file://`)
Double-click [`viewer/index.html`](viewer/index.html) in any desktop browser (zero build step, zero CDNs, zero network calls):
- Switch across **4 embedded live-signed Ed25519 receipts**: **`NO_GO · RC1`**, **`HOLD · RC2 (3-hop)`**, **`GO · GA 2.4.0`**, and a real-world zero-config audit of **`relatedb/relate` (682 real ADRs, 89 ≥3-hop chains)**.
- Hover or click any hazard card to animate its exact multi-hop chain in the SVG graph; click any graph node to filter cards; click **`View Cypher ↗`** to inspect the exact Cypher 25 query embedded in `report.json`.
- Click **`Simulate 1-Byte Tamper`** to forge the verdict in memory (`NO_GO` → `GO`) and watch the built-in WebCrypto Ed25519 verifier catch the SHA-256 payload mismatch offline in real time — or drag-and-drop your own `report.json` / `*.receipt.json`.

### 2. CLI, Persistent `.rl` Stores & Zero-Config Real Repos
```bash
pip install -e ".[dev,relate]"

# 1. Evaluate committed, persisted Relate .rl databases directly (read-only, zero disk mutation)
release-check check demo/failing_release.rl --format markdown   # exit 3 = NO_GO
release-check check demo/hold_release.rl --format markdown      # exit 2 = HOLD (3-hop chain D-01 -> D-02 -> D-04)
release-check check demo/clean_release.rl --format markdown     # exit 0 = GO

# 2. Trace WHY Finding F-01 blocks RC1 (waived by D-01, revoked by D-02)
release-check explain demo/failing_release.rl F-01

# 3. Counterfactual what-if inside an isolated Relate transaction with rollback:
#    "What breaks in clean_release.rl if we revoke active waiver D-03?" (flips GO -> NO_GO, exits 3)
release-check what-if demo/clean_release.rl --revoke-decision D-03

# 4. Compare RC1 -> RC2 -> GA directly across .rl databases
release-check diff demo/failing_release.rl demo/hold_release.rl
release-check diff demo/failing_release.rl demo/clean_release.rl

# 5. Zero-config audit of ANY real Git repo (auto-discovers docs/adr/ + ingests JUnit XML & SARIF 2.1.0!)
pytest --junitxml=pytest.xml
release-check check . --from-git --junit pytest.xml --backend relate --format markdown

# Or point at a repo with a real ADR vault (e.g. relatedb/relate's 682 ADRs!) — zero policy JSON needed:
# release-check check /path/to/relate --from-git --since v1.5.0 --backend relate --db relate.rl

# 6. Sign & verify an offline Ed25519 receipt (exits 0 = VALID; drop onto viewer/index.html too!)
release-check check demo/failing_release.rl --sign failing.receipt.json
release-check verify failing.receipt.json
```

---

## Status & Verification

- **All three Relate backends verified at exact parity:** Native `relate-db 1.5.0` Python SDK (`relate-sdk`), standalone `relate v1.5.0` CLI (`relate-cli`), and pure-Python `--replay` (`memory`) execute all six `queries/*.cypher` files — including nested `NOT EXISTS { ... }`, `COUNT { ... }`, and variable-length `[:SUPERSEDES*1..16]` path comprehensions — with verified row-for-row and path-for-path parity across `check`, `what-if`, `explain`, and `diff` (`tests/test_release_check.py`, 25 tests covering both live `relate-db` and cold no-`relate-db` modes).
- **Complete three-verdict persistent `.rl` suite included:** [`demo/failing_release.rl`](demo/failing_release.rl) (`NO_GO`, RC1), [`demo/hold_release.rl`](demo/hold_release.rl) (`HOLD`, RC2 with 3-hop `D-01 → D-02 → D-04` supersession chain), and [`demo/clean_release.rl`](demo/clean_release.rl) (`GO`, GA 2.4.0), backed by matching fixtures under `fixture_repo/`.
- **Zero-config real-toolchain ingestion:** `--from-git` scans real `git log` history, live on-disk SHA-256 digests, and Python (AST) / Rust / TypeScript-JS public symbols; auto-discovers Markdown ADRs (`docs/adr/`, supporting both Relate's YAML-frontmatter vault format and MADR/Nygard ADRs) plus doc citations; and natively imports **SARIF 2.1.0** (`--sarif`, CodeQL/Semgrep/Trivy/Bandit/Ruff) and **JUnit XML** (`--junit`, pytest/cargo nextest/Jest) — verified live with zero manual policy JSON on `relatedb/relate` (682 real ADRs, 149 docs, 511 files, 1,693 symbols, 453 superseded ADR refs including 89 ≥3-hop chains).
- **Standalone offline viewer & WebCrypto Ed25519 verifier:** [`viewer/index.html`](viewer/index.html) runs with zero network requests and zero console errors directly from `file://`, with automated Python Ed25519 + Node WebCrypto tests in `tests/test_release_check.py`.
- **Cold-environment smoke record:** Full fresh-venv verification results (cold `--replay`, live `relate-db 1.5.0`, and headless Chrome `file://` viewer checks) are documented in [`SMOKE.md`](SMOKE.md).

---

## Why a Graph (and Why Relate)?

Release readiness breaks at the **joins**, not inside any single file:
- A critical review finding was waived by Decision `D-01`, **but Decision `D-02` superseded `D-01`** — is the finding still waived?
- A security doc cites `D-01`, **which was transitively superseded by `D-02` → `D-04`** — what is the active governing decision?
- A release note claims *"Rate limiting rejects >100 req/min"*, **but `src/auth/rate_limit.py` changed in commit `c-101` after verification** — is the doc stale?
- A high-risk payment module changed in this release — **is it covered by a passing test suite**?
- A packaged build artifact derives from `src/crypto/signer.py`, **whose live SHA-256 on disk changed after build** — is the artifact drifted?
- **What happens if we revoke waiver `D-03`, or rebuild the drifted wheel and waive `F-01`?** A transactional Relate counterfactual answers immediately without mutating the stored graph.

A single embedded Relate `.rl` file stores the complete release topology (`Release`, `Commit`, `File`, `Symbol`, `DocClaim`, `TestSuite`, `Finding`, `Decision`, `Artifact`) with per-label `id` indexes and answers every question through readable, auditable Cypher 25 queries under `queries/`.

## Six Cypher 25 Decision Queries

| Query | File | Verdict Impact | Multi-Hop Pattern |
|---|---|---|---|
| Unwaived Blockers | `queries/unwaived_blockers.cypher` | `NO_GO` | `Release -> Commit -> File <- Finding` with no active (unsuperseded) `Decision -[:WAIVES]-> Finding` |
| Artifact Provenance Drift | `queries/artifact_provenance_drift.cypher` | `NO_GO` | `Release -[:BUILDS]-> Artifact -[:DERIVES_FROM]-> File` where `input_sha256 <> file.sha256` |
| Stale Doc Claims | `queries/stale_doc_claims.cypher` | `HOLD` | Active `DocClaim -[doc:DOCUMENTS]-> File <-[:TOUCHES]- Commit <-[:INCLUDES]- Release` modified after verification or per-target `doc.source_sha <> f.sha256` |
| Superseded References | `queries/superseded_references.cypher` | `HOLD` | Active `DocClaim -[:REFERENCES]-> old:Decision <-[:SUPERSEDES*1..16]- active:Decision` resolving full multi-hop lineage to the governing decision |
| Untested Risk Surface | `queries/untested_risk_surface.cypher` | `HOLD` | High-risk `File` touched by `Release` with no passing `TestSuite -[:COVERS]-> File` |
| Blast Radius Summary | `queries/blast_radius_summary.cypher` | Context | Counts of commits, files, symbols, doc claims, findings, tests, decisions, and artifacts reachable from `Release` |

---

## CLI Command Reference

| Command | What it does |
|---|---|
| `release-check check <target>` | Evaluate a `.rl` file (read-only), fixture dir, Git repo (`--from-git`), or snapshot JSON → `GO` (`0`), `HOLD` (`2`), `NO_GO` (`3`). Supports `--backend`, `--db`, `--replay`, `--sarif`, `--junit`, `--policy`, `--out`, `--sign`, `--cypher-out`, `--format {text,markdown,json}`. |
| `release-check what-if <target>` | Run counterfactual mutations (`--revoke-decision`, `--waive`, `--pass-suite`, `--rebuild-artifact`) inside an isolated Relate transaction with rollback, showing verdict & hazard deltas without touching disk `.rl` files. |
| `release-check explain <target> <entity>` | Trace any entity's (`F-01`, `D-01`, `src/crypto/signer.py`, or `Label:id`) Cypher neighborhood, causal lineage (e.g. revoked waivers, SHA drift), and hazard involvement. |
| `release-check diff <before> <after>` | Compare two releases (`.rl` databases, fixture dirs, or snapshots) and classify resolved, newly introduced, and persisting hazards. |
| `release-check scan <dir> --out snap.json` | Scan a fixture dir or Git repo (`--from-git`) into a canonical graph snapshot JSON and optional Cypher 25 seed script (`--cypher-out`). |
| `release-check verify <receipt.json>` | Verify a signed Ed25519 receipt offline (`0` = `VALID`, `1` = `INVALID`). |

### GitHub Actions / CI Drop-In

See [`examples/github-action-release-check.yml`](examples/github-action-release-check.yml) for a ready-to-copy workflow that runs `release-check check . --from-git --backend relate --format markdown >> "$GITHUB_STEP_SUMMARY"` and uploads the `.rl` database and signed receipt as CI artifacts. This repository's own [`.github/workflows/ci.yml`](.github/workflows/ci.yml) tests both the native `relate-db` and cold zero-dependency `--replay` environments.

---

## Inspecting the Persistent `.rl` Graph (Python, Relate CLI, or AI Agents via MCP)

Three persistent Relate databases are committed directly under `demo/`:
- [`demo/failing_release.rl`](demo/failing_release.rl) (`release_id = 'rel-2.4.0-rc1'`, `NO_GO`)
- [`demo/hold_release.rl`](demo/hold_release.rl) (`release_id = 'rel-2.4.0-rc2'`, `HOLD`)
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

**2. Query from the terminal (`relate` CLI v1.5.0):**
```bash
relate --database demo/hold_release.rl --read-only \
  -c "MATCH (c:DocClaim)-[:REFERENCES]->(old:Decision) MATCH p=(gov:Decision)-[:SUPERSEDES*1..16]->(old) WHERE NOT EXISTS { MATCH (:Decision)-[:SUPERSEDES]->(gov) } RETURN c.id, [n IN reverse(nodes(p)) | n.id] AS lineage"
```

**3. Connect an AI coding agent over MCP (`relate serve`) or inspect in Neo4j Browser (`--bolt`):**
```bash
# Streamable HTTP MCP server (for agents) + Bolt (for Neo4j Browser / cypher-shell)
relate serve --database demo/failing_release.rl --read-only --mcp 8000 --bolt 7687

# Or stdio MCP transport directly for Claude Code / Cursor / MCP hosts:
relate serve --database demo/failing_release.rl --read-only --mcp stdio
```
Once connected (e.g., from Claude Code, Cursor, or any MCP client), ask the agent multi-hop release questions directly against the live graph:
- *"Why is `rel-2.4.0-rc1` marked `NO_GO`? Trace the exact path from each finding to its commit and waiver history."*
- *"Which findings are currently waived by an active decision, and what breaks if we revoke `D-03`?"*
- *"Which security doc claims cite a superseded decision or point to files modified after verification?"*

---

## Relate Backends & Exit Codes

- `--backend auto` (default): uses native `relate-db` Python SDK (`.rl` file) if installed, falls back to the `relate` CLI binary on `PATH` if present, and otherwise uses the built-in pure-Python deterministic graph engine (ensuring zero-install cold-machine execution and `--replay` reproducibility).
- `--backend relate`: requires native `relate-db` or the `relate` CLI binary (fails loudly if neither is installed).
- `--backend memory` / `--replay`: forces the deterministic pure-Python evaluator (byte-identical reports and fixed replay receipt timestamps).

| Exit Code | Meaning |
|---|---|
| `0` | `GO` (all release checks clear), `explain` succeeded, or `verify` returned `VALID` |
| `2` | `HOLD` (no blockers/drift, but stale docs, superseded references, or untested high-risk files) |
| `3` | `NO_GO` (unwaived critical/high finding or artifact provenance drift) |
| `1` | Usage/runtime error or `verify` returned `INVALID` |

## Offline Receipt Verification

Signed receipts follow the open `attestation_version: 1` (`portable_artifact`) Ed25519 envelope specification: canonical sorted compact UTF-8 JSON, `sha256:` payload hash, 7-field protected header, and `ed25519:<16-hex>` key fingerprint. Every signed receipt verifies offline in two ways:
1. CLI: `release-check verify receipt.json`
2. Browser: drag-and-drop directly onto [`viewer/index.html`](viewer/index.html) (uses WebCrypto `Ed25519` + `SHA-256` with zero network calls).

## Tool Stack Disclosure

- **Relate by Neo4j capabilities used:** Embedded `relate-db` (`1.5.0`) Python SDK (`relate.connect` read-only and read-write, `Connection.execute`, `Cursor.data`, `autocommit=False` / `commit` / `rollback`, `flush`), per-label `CREATE INDEX ... IF NOT EXISTS`, single-file persistent `.rl` graph storage (`demo/failing_release.rl`, `demo/hold_release.rl`, `demo/clean_release.rl`), Cypher 25 multi-hop queries including nested `NOT EXISTS { ... }`, `COUNT { ... }`, and variable-length `[:SUPERSEDES*1..16]` path comprehensions (`queries/*.cypher`), transactional counterfactual Cypher mutations (`what-if`), and `relate` CLI / `relate serve` (MCP + Bolt) read-only agent inspection workflows.
- **Third-party libraries:** Python standard library (`ast`, `hashlib`, `json`, `re`, `subprocess`, `argparse`, `xml.etree.ElementTree` for SARIF/JUnit/ADR ingestion), optional `cryptography` (Ed25519 receipt signing & verification), vanilla HTML/CSS/JS + browser WebCrypto API in `viewer/index.html` (zero external libraries or CDNs), and `pytest` (test suite).
- **AI / agentic coding tools used during development:** AI coding assistants (Gemini and Claude) were used for code drafting, viewer authoring, test authoring, and documentation review; all code, Cypher queries, `relate-db 1.5.0` execution, transactional counterfactuals, offline WebCrypto verification, and parity assertions were executed and verified locally via `pytest` and headless Chrome (`SMOKE.md`).
