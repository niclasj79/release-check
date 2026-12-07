<p align="center">
  <img src="docs/assets/logo-banner.svg" alt="Release Check — Graph-native release gates on Relate by Neo4j" width="720" />
</p>

<p align="center">
  <a href="https://niclasj79.github.io/release-check/"><img src="https://img.shields.io/badge/Live_Viewer-Interactive_Graph_%26_Tamper_Demo-0ea5e9?style=flat-square" alt="Live Interactive Viewer" /></a>
  <a href="https://github.com/niclasj79/release-check/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/CI-pytest_%2B_Relate_1.5.0-10b981?style=flat-square" alt="CI Status" /></a>
  <img src="https://img.shields.io/badge/Built_on-Relate_by_Neo4j-38bdf8?style=flat-square" alt="Built on Relate by Neo4j" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3b82f6?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/License-Apache_2.0-64748b?style=flat-square" alt="Apache 2.0 License" />
</p>

> **Your CI is green and your release says `GO` — except the waiver on a critical bug was revoked two decisions ago, and `signer.py` changed after the release wheel was built.**

**Release Check** connects commits, changed files, security scans (SARIF), test suites (JUnit), architecture decisions (ADRs), docs, and build artifacts inside a single embedded **Relate by Neo4j (`.rl`)** graph file. It runs deterministic **Cypher 25** rules across the joins — with **zero LLM in the verdict path** — returning a clear **`GO` / `HOLD` / `NO_GO`** decision plus a signed, offline-verifiable cryptographic receipt.

**Proven zero-config on Relate itself:** Pointed straight at [`relatedb/relate`](https://github.com/relatedb/relate) (`v1.5.0..HEAD`, zero policy JSON), Release Check automatically mapped **682 real architecture decision records, 149 docs, 511 files, and 1,693 Rust/Python/TypeScript symbols** in ~18 seconds — uncovering **89 real multi-hop chains** where active docs (including `AGENTS.md`) still cited decisions superseded three to five hops ago.

<p align="center">
  <a href="https://niclasj79.github.io/release-check/">
    <img src="docs/assets/viewer-nogo-tamper.png" alt="Release Check Offline Viewer — NO_GO multi-hop evidence graph and live WebCrypto Ed25519 tamper detection" width="100%" />
  </a>
  <br />
  <em>Interactive single-file viewer (<a href="viewer/index.html"><code>viewer/index.html</code></a> · <a href="https://niclasj79.github.io/release-check/">open live via GitHub Pages</a>): click <strong>Simulate Tamper</strong> to forge <code>NO_GO → GO</code> and watch the browser's offline WebCrypto Ed25519 verifier catch the SHA-256 mismatch in real time.</em>
</p>

---

## See It on a Real Repo (682 ADRs, Zero Config)

<p align="center">
  <img src="docs/assets/viewer-relate-682adr.png" alt="Zero-config Release Check audit of relatedb/relate showing 5-hop ADR supersession chains and Cypher 25 query" width="100%" />
  <br />
  <em>Embedded live-signed sample inside <code>viewer/index.html</code>: real 5-hop <code>SUPERSEDES</code> chains auto-discovered in <code>relatedb/relate</code> alongside the exact Cypher 25 query that found them.</em>
</p>

---

## Why Releases Break at the Joins

Individual tools only see their own silo. Release Check maps the connections that break a release candidate (`demo/failing_release.rl` — `rel-2.4.0-rc1`):

```mermaid
flowchart LR
  R["Release: rel-2.4.0-rc1"] --> C1["Commit: c-101"]
  R --> ART["Artifact: payments-service.whl"]
  C1 --> F1["File: src/auth/rate_limit.py"]
  C1 --> F2["File: src/crypto/signer.py"]
  F1 --> FN1["Finding: F-01 (critical)"]
  D1["Decision: D-01 (waived F-01)"] -. "REVOKED BY" .-> D2["Decision: D-02"]
  D1 --> FN1
  ART -. "SHA-256 DRIFT" .-> F2
  DC1["DocClaim: docs/security.md"] -. "STALE AFTER c-101" .-> F1
```

- **Revoked waiver (`NO_GO`):** Security waived critical bug `F-01` under `D-01`. Architecture later replaced `D-01` with `D-02`, so the waiver is gone and the release is blocked.
- **Post-build drift (`NO_GO`):** `payments-service.whl` was built against an older digest of `src/crypto/signer.py` than the file currently on disk.
- **Stale docs, superseded ADRs & untested risk (`HOLD`):** `docs/security.md` was verified before `c-101` touched `rate_limit.py` and still cites revoked `D-01`; `src/payments/ledger.py` changed while its test suite failed.

---

## Use It in CI in 3 Lines

Drop Release Check into any GitHub Actions pipeline with your existing test and security scan outputs (full workflow in [`examples/github-action-release-check.yml`](examples/github-action-release-check.yml)):

```bash
pip install -e ".[relate]"
pytest --junitxml=pytest.xml                                  # or cargo nextest / Jest JUnit + CodeQL/Semgrep SARIF
release-check check . --from-git --junit pytest.xml --sarif scan.sarif --format markdown --sign release.receipt.json
```

Exit codes follow standard CI gate semantics: **`0`** = `GO`, **`2`** = `HOLD` (review required), **`3`** = `NO_GO` (blocked), **`1`** = error / invalid receipt. Markdown ADRs under `docs/adr/` are auto-discovered with zero config.

---

## 60-Second Walkthrough (Works Offline on Any Machine)

### 1. Zero-install visual inspection
Open [`viewer/index.html`](viewer/index.html) directly from `file://` (or visit the [live GitHub Pages build](https://niclasj79.github.io/release-check/)) — zero build step, zero CDNs, zero external network requests. Switch across **4 live-signed samples** (`NO_GO · RC1`, `HOLD · RC2 3-hop`, `GO · GA 2.4.0`, and `Real Repo · relatedb/relate 682 ADRs`), click **`Simulate Tamper`** to test offline Ed25519 verification, or drop your own `report.json` / `*.receipt.json`.

### 2. Zero-dependency deterministic `--replay` (works without `relate-db`)
```bash
pip install -e ".[dev]"
release-check check fixture_repo/failing_release --replay
```
```text
Release Check [rel-2.4.0-rc1]: NO_GO (backend=memory, digest=sha256:c025f6533e8ccfa0...)
  - unwaived_blockers: 2 (NO_GO)
  - artifact_provenance_drift: 1 (NO_GO)
  - stale_doc_claims: 1 (HOLD)
  - superseded_references: 1 (HOLD)
  - untested_risk_surface: 1 (HOLD)
```

### 3. Query committed `.rl` graphs, trace causal lineage, and simulate `what-if` safely
Install Relate (`pip install -e ".[relate]"`) to evaluate the three committed persistent databases directly (read-only, zero disk mutation):

```bash
# Evaluate RC1 (NO_GO, exit 3), RC2 (HOLD 3-hop chain, exit 2), and GA (GO, exit 0)
release-check check demo/failing_release.rl --format markdown
release-check check demo/hold_release.rl --format markdown
release-check check demo/clean_release.rl --format markdown

# Trace WHY critical finding F-01 is blocking RC1
release-check explain demo/failing_release.rl F-01
```
```text
Explain [rel-2.4.0-rc1] Finding:F-01 (verdict=NO_GO, backend=relate-sdk)
  * Finding F-01 was waived by Decision D-01, but D-01 was superseded (D-01 -> D-02), so the waiver is revoked.
  Incoming edges:
    <- [:WAIVES] <- Decision:D-01
  Outgoing edges:
    -> [:FLAGS] -> File:src/auth/rate_limit.py
    -> [:FLAGS] -> Symbol:src/auth/rate_limit.py::enforce_rate_limit
  Hazard involvement:
    - unwaived_blockers: Release:rel-2.4.0-rc1 -> Commit:c-101 -> File:src/auth/rate_limit.py -> Finding:F-01
```

```bash
# What-If simulation inside an isolated Relate transaction with automatic rollback (0 disk bytes changed):
release-check what-if demo/clean_release.rl --revoke-decision D-03
```
```text
What-If [rel-2.4.0]: GO -> NO_GO (backend=relate-sdk)
  * revoke_decision: D-03
  - unwaived_blockers: 0 -> 1 (+1)
  - superseded_references: 0 -> 1 (+1)
```

```bash
# Compare RC1 -> RC2 -> GA, and sign/verify an offline Ed25519 receipt
release-check diff demo/failing_release.rl demo/hold_release.rl
release-check check demo/failing_release.rl --sign failing.receipt.json
release-check verify failing.receipt.json
```

---

## Six Auditable Cypher 25 Queries

Every verdict is computed by six readable Cypher 25 queries under [`queries/`](queries/) — also embedded verbatim inside `report.json` so anyone can audit the exact logic offline:

| Query | File | Gate | Multi-Hop Graph Join |
|---|---|---|---|
| Unwaived Blockers | [`unwaived_blockers.cypher`](queries/unwaived_blockers.cypher) | `NO_GO` | `Release -> Commit -> File <- Finding` with no active (unsuperseded, non-expired `expires_at`) `Decision -[:WAIVES]-> Finding` |
| Artifact Provenance Drift | [`artifact_provenance_drift.cypher`](queries/artifact_provenance_drift.cypher) | `NO_GO` | `Release -[:BUILDS]-> Artifact -[:DERIVES_FROM]-> File` where `input_sha256 <> file.sha256` |
| Stale Doc Claims | [`stale_doc_claims.cypher`](queries/stale_doc_claims.cypher) | `HOLD` | Active `DocClaim -[doc:DOCUMENTS]-> File <-[:TOUCHES]- Commit <-[:INCLUDES]- Release` modified after verification or `doc.source_sha <> f.sha256` |
| Superseded References | [`superseded_references.cypher`](queries/superseded_references.cypher) | `HOLD` | Active `DocClaim -[:REFERENCES]-> old:Decision <-[:SUPERSEDES*1..16]- gov:Decision` tracing full multi-hop lineage |
| Untested Risk Surface | [`untested_risk_surface.cypher`](queries/untested_risk_surface.cypher) | `HOLD` | High-risk `File` touched by `Release` with no passing `TestSuite -[:COVERS]-> File` |
| Blast Radius Summary | [`blast_radius_summary.cypher`](queries/blast_radius_summary.cypher) | Context | Reachable counts across commits, files, symbols, findings, decisions, doc claims, test suites, and artifacts |

---

## Relate Mode & Measured Empirical Results

- **Relate mode:** **`Single file`** (`.rl`) — chosen so every release compiles into one self-contained, indexed, read-only inspectable artifact (`demo/failing_release.rl`, `demo/hold_release.rl`, `demo/clean_release.rl`) that uploads cleanly in CI, runs `what-if` counterfactuals via isolated transactions with rollback, and opens directly in Python (`relate-db`), `relate` CLI, and `relate serve --mcp` with zero server setup.
- **Minimal causal proof export (`--export-proof proof.rl`):** Shrinks a full repository `.rl` database down to *only* the causal nodes and edges reproducing the verdict — verified mechanically for exact verdict & 5-check parity before returning.

| Target / Benchmark | Config Needed | Scale Scanned | Verdict & Key Findings | Parity / Artifact Proof |
|---|---|---|---|---|
| **`relatedb/relate`** (`v1.5.0..HEAD`) | **Zero config** (`--from-git` only) | 35 commits · 511 files · 1,693 Rust/Py/TS symbols · **682 real ADRs** · 149 docs | **`HOLD`** (`exit 2`): **453 superseded ADR refs** (including **89 ≥3-hop chains** such as `AGENTS.md → ADR-0046 → ADR-0116 → ADR-0307`) in ~18.7 s | `--export-proof`: **3,071 → 440 nodes / 4,194 → 835 edges (`-82.5%`, 1.93 MB → 369 KB)** with verified identical `HOLD` parity |
| **`neo4j/neo4j-python-driver`** (`6.3.0..HEAD`) | `--from-git` + sample policy | 28 commits · 317 files · **2,233 Python AST symbols** | **`GO`** (`exit 0`) with live SHA-256 provenance binding across release files | Signed Ed25519 receipt verified offline |
| **`release-check` self-audit** (`.`) | **Zero policy JSON** (`pytest --junitxml`) | Live repo commits + JUnit XML coverage | **`GO`** (`exit 0`, `relate-sdk`) | Verified in CI & local smoke |
| **`demo/*.rl` triad** (`failing`, `hold`, `clean`) | Committed `.rl` stores | 3-verdict suite (`NO_GO` / `HOLD` 3-hop / `GO`) | Exact row-for-row & path-for-path parity across `relate-sdk`, `relate-cli`, and `--replay` | 0 disk bytes mutated on read-only `check` and transactional `what-if` |

---

## Inspect with Relate CLI, Python, or AI Coding Agents (MCP)

Three indexed persistent Relate databases are committed under `demo/`:
[`demo/failing_release.rl`](demo/failing_release.rl) (`NO_GO`), [`demo/hold_release.rl`](demo/hold_release.rl) (`HOLD`, 3-hop `D-01 → D-02 → D-04`), and [`demo/clean_release.rl`](demo/clean_release.rl) (`GO`).

**1. Connect an AI coding agent over Relate's built-in MCP server (`relate serve`):**
```bash
# stdio MCP for Claude Code / Cursor / MCP hosts:
relate serve --database demo/failing_release.rl --read-only --mcp stdio

# Or Streamable HTTP MCP + Bolt (for Neo4j Browser / cypher-shell):
relate serve --database demo/failing_release.rl --read-only --mcp 8000 --bolt 7687
```

Example agent Q&A over `demo/failing_release.rl`:
> **User:** *"Why is `rel-2.4.0-rc1` blocked, and which waiver got revoked?"*
>
> **Agent (running `unwaived_blockers.cypher` + `artifact_provenance_drift.cypher` via Relate MCP):**
> *"`rel-2.4.0-rc1` is `NO_GO` for three reasons: (1) critical finding `F-01` on `src/auth/rate_limit.py` (touched in `c-101`) was waived by `D-01`, but `D-02` superseded `D-01` — revoking the waiver; (2) high finding `F-02` on `src/payments/ledger.py` (`c-102`) has no waiver; (3) `payments-service-2.4.0rc1-py3-none-any.whl` drifted after `src/crypto/signer.py` changed post-build (`input_sha256: sha256:deadbeef…` ≠ live file hash)."*

**2. Query directly with the `relate` CLI v1.5.0 or Python SDK:**
```bash
relate --database demo/hold_release.rl --read-only \
  -c "MATCH (c:DocClaim)-[:REFERENCES]->(old:Decision) MATCH p=(gov:Decision)-[:SUPERSEDES*1..16]->(old) WHERE NOT EXISTS { MATCH (:Decision)-[:SUPERSEDES]->(gov) } RETURN c.id, [n IN reverse(nodes(p)) | n.id] AS lineage"
```

```python
import relate
from pathlib import Path

conn = relate.connect("demo/failing_release.rl", read_only=True)
cypher = Path("queries/unwaived_blockers.cypher").read_text(encoding="utf-8")
print(conn.execute(cypher, {"release_id": "rel-2.4.0-rc1"}).data())
conn.close()
```

---

## CLI Reference

| Command | Purpose |
|---|---|
| `release-check check <target>` | Evaluate a `.rl` file (read-only), fixture dir, Git repo (`--from-git`), or snapshot JSON → `GO` (`0`), `HOLD` (`2`), `NO_GO` (`3`). Supports `--backend {auto,relate,memory}`, `--db`, `--export-proof`, `--replay`, `--sarif`, `--junit`, `--policy`, `--out`, `--sign`, `--cypher-out`, `--format {text,markdown,json}`. |
| `release-check what-if <target>` | Simulate mutations (`--revoke-decision`, `--waive`, `--pass-suite`, `--rebuild-artifact`) inside an isolated Relate transaction with rollback — zero disk changes. |
| `release-check explain <target> <entity>` | Trace any entity (`F-01`, `D-01`, `src/crypto/signer.py`, or `Label:id`) across incoming/outgoing edges, causal notes, and active hazards. |
| `release-check diff <before> <after>` | Compare two releases (`.rl` files, fixture dirs, or snapshots) and list resolved, newly introduced, and persisting hazards. |
| `release-check scan <dir> --out snap.json` | Scan a fixture dir or Git repo (`--from-git`) into a canonical graph snapshot JSON and optional Cypher 25 seed script (`--cypher-out`). |
| `release-check verify <receipt.json>` | Verify a signed Ed25519 receipt offline (`0` = `VALID`, `1` = `INVALID`). |

---

## Limitations

To be upfront about what works out of the box vs. what needs structured CI inputs:
- **Zero-config `--from-git` alone** always builds the Git commit/file/symbol blast radius, flags untested high-risk files, and auto-discovers Markdown ADRs + superseded citations under `docs/adr/` (both YAML frontmatter and MADR/Nygard styles).
- **Security findings and test coverage** require passing standard CI outputs (`--sarif` from CodeQL/Semgrep/Trivy/Bandit/Ruff and `--junit` from pytest/cargo nextest/Jest) — without them, those two checks stay empty or flag touched high-risk files as untested.
- **Explicit waivers, doc-to-file SHA claims, and build-artifact input hashes** require either structured ADR/manifest metadata or an optional `--policy` overlay JSON (see [`examples/self-check-policy.json`](examples/self-check-policy.json)).
- **Symbol extraction** currently parses Python (stdlib `ast`), Rust, and TypeScript/JavaScript; other languages are tracked at the file + SHA-256 level.

---

## Verification

- **Exact parity across all 3 backends:** Native `relate-db 1.5.0` Python SDK (`relate-sdk`), standalone `relate v1.5.0` CLI (`relate-cli`), and pure-Python `--replay` (`memory`) are tested row-for-row and path-for-path across `check`, `what-if`, `explain`, and `diff` in [`tests/test_release_check.py`](tests/test_release_check.py).
- **Offline viewer & WebCrypto verification:** Automated tests confirm zero external URLs / zero `fetch()` calls in `viewer/index.html`, verify all 4 embedded signed receipts with both Python Ed25519 and Node WebCrypto, and validate headless Chrome rendering on desktop (1440px, 2×) and mobile (390px, zero horizontal overflow).
- **Cold-machine smoke record:** Full fresh-venv walkthrough results (cold `--replay` without `relate-db`, live `relate-db 1.5.0`, and offline viewer checks) are documented in [`SMOKE.md`](SMOKE.md).

## Tool Stack Disclosure

- **Relate by Neo4j capabilities used:** Embedded `relate-db` (`1.5.0`) Python SDK (`relate.connect` read-only and read-write, `Connection.execute`, `Cursor.data`, `autocommit=False` / `commit` / `rollback`, `flush`), per-label `CREATE INDEX ... IF NOT EXISTS`, single-file persistent `.rl` graph storage (`demo/failing_release.rl`, `demo/hold_release.rl`, `demo/clean_release.rl`), Cypher 25 multi-hop queries including nested `NOT EXISTS { ... }`, `COUNT { ... }`, and variable-length `[:SUPERSEDES*1..16]` path comprehensions (`queries/*.cypher`), transactional `what-if` Cypher mutations with rollback, and `relate` CLI / `relate serve` (MCP + Bolt) read-only agent workflows.
- **Third-party libraries:** Python standard library (`ast`, `hashlib`, `json`, `re`, `subprocess`, `argparse`, `xml.etree.ElementTree` for SARIF/JUnit/ADR ingestion), optional `cryptography` (Ed25519 receipt signing & verification), vanilla HTML/CSS/JS + browser WebCrypto API in `viewer/index.html` (zero external libraries or CDNs), and `pytest` (test suite).
- **AI / agentic coding tools used during development:** AI coding assistants (Gemini and Claude) were used for code drafting, viewer authoring, test authoring, and documentation review; all code, Cypher queries, `relate-db 1.5.0` execution, transactional rollbacks, offline WebCrypto verification, and parity assertions were executed and verified locally via `pytest` and headless Chrome (`SMOKE.md`).

## Origin & Open Receipt Format

The offline Ed25519 receipt format (`attestation_version: 1` — a self-contained JSON envelope pairing a canonical SHA-256 payload digest with a signed 7-field header) and evidence-provenance model grew out of [TLDR-G](https://tldr-g.ai), a knowledge rendering engine for verifiable organizational memory. Release Check is a standalone Apache-2.0 tool with zero private dependencies.

Release Check signs its verdicts as `payload_type: "release_verdict"`. TLDR-G signs its answers in the same envelope (`render_trace` and related types), so each tool's verifier checks the other's signed receipts offline: `tests/fixtures/` holds a TLDR-G conformance vector, and TLDR-G's test suite carries a Release Check one. Receipts signed before 2026-12-07 carry `"portable_artifact"` and still verify.
