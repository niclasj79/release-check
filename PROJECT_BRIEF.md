# Release Check — Project Brief & Team Coordination Guide

**Event:** Relate by Neo4j Hackathon (Devpost)
**Hard Deadline:** **Thursday, Dec 11, 2026 at 18:00 PST** (**Friday, Dec 12, 2026 at 03:00 CET**)
**Target Submit:** **Thursday, Dec 11, 2026 at 18:00 CET** (9-hour buffer before Devpost closes)
**Repository:** `niclasj79/release-check` (standalone **Apache-2.0**; zero private repo dependencies, zero cloud services, zero API keys)
**Team:** **Niclas** (Core 75% — engine, Relate backend, Cypher queries, receipts, Devpost & demo) · **Niki** (Contributor 25% — fixtures, static offline viewer, cold-machine judge smoke)

*This document is the single shared project brief for Niclas and Niki. It supersedes `NIKI_SPEC.md`.*

---

## 1. What We Are Building (30-Second Pitch)

**Release Check** models a software release as a typed evidence-dependency graph inside an embedded **Relate by Neo4j** (`.rl`) database, runs **six multi-hop Cypher 25 decision queries**, outputs a deterministic **`GO` / `HOLD` / `NO_GO`** verdict with exact multi-hop evidence paths, and optionally signs an offline-verifiable Ed25519 receipt.

Why a graph (and why Relate)? Release readiness breaks at the **joins**, not inside any single file:
- A critical finding was waived by Decision `D-01`, **but `D-02` superseded `D-01`** → the finding is an unwaived blocker (`NO_GO`).
- A packaged wheel was built from `src/crypto/signer.py`, **whose live SHA-256 on disk changed after build** → artifact provenance drift (`NO_GO`).
- Security docs claim *"Rate limiting rejects >100 req/min"*, **but `src/auth/rate_limit.py` changed in a later commit** → stale doc claim (`HOLD`).
- A doc claim still cites `D-01`, **which `D-02` superseded** → superseded decision reference (`HOLD`).
- A high-risk payment file changed, **and its test suite failed** → untested risk surface (`HOLD`).

A hackathon judge should understand the problem, run one command, and inspect the exact multi-hop proof chains in under 60 seconds — completely offline.

---

## 2. Current State (Honest Baseline — Dec 2, 2026)

### Already built and passing on `main`
- **Graph model & scanner** (`src/release_check/scanner.py`) — reads `release-manifest.json` **or** real Git repositories (`--from-git`: `git log` commits, touched files, live on-disk SHA-256 hashes, Python AST symbols, per-target `DOCUMENTS.source_sha` binding, plus optional `release-policy.json` overlay).
- **Native `relate-db 1.5.0` backend + verified parity** (`src/release_check/graph.py`) — executes all six Cypher 25 decision queries (`queries/*.cypher`, including transitive `[:SUPERSEDES*1..16]` lineage) natively against `.rl` files via indexed single-transaction `UNWIND` seeding and read-only `.rl` querying (`release-check check demo/failing_release.rl`), verified row-for-row and path-for-path against the deterministic `--replay` memory evaluator.
- **Counterfactual simulation, entity explanation & release diffing** (`src/release_check/simulate.py`, `src/release_check/analyze.py`) — `release-check what-if` (transactional Cypher mutations + rollback without mutating disk `.rl`), `release-check explain`, and `release-check diff` across `.rl` files, directories, or snapshots.
- **CI-ready outputs, workflows & persistent `.rl` demo stores** (`src/release_check/formatters.py`, `demo/failing_release.rl`, `demo/clean_release.rl`, `.github/workflows/ci.yml`, `examples/`) — `--format markdown|json` GitHub PR summaries, committed indexed `.rl` databases verified read-only, drop-in GitHub Actions gate template, and `examples/self-check-policy.json` auditing this repo itself.
- **Verdict engine & Ed25519 receipts** (`src/release_check/verdict.py`, `src/release_check/receipt.py`) — schema-pinned `report.json` (`release-check-report/1`) with inline Cypher 25 query text (`cypher`) for offline `file://` viewing, plus offline Ed25519 receipts cross-verified under Node against standalone `verify.html`.
- **CLI & test suite** (`src/release_check/cli.py`, `tests/test_release_check.py`) — starter fixtures (`fixture_repo/failing_release/`, `fixture_repo/clean_release/`) and 20 tests passing across native `relate-db 1.5.0` and cold replay environments.

### Remaining work before Dec 11 submission
- **Niki (25%):** polish `fixture_repo/` + add `fixture_repo/hold_release/`, build standalone offline `viewer/index.html`, and run the Dec 9–10 cold-machine judge smoke (`SMOKE.md`).
- **Niclas (75%):** Devpost registration, collaborator setup + two short syncs, 1–2 min demo video, flipping the repo public with GitHub topic tag `relate`, and Devpost submission.

---

## 3. Ownership & Boundary Map (Boxed 75/25 Split)

The repo is partitioned into **disjoint write scopes** so Niclas and Niki can work in parallel without merge conflicts.

| Area / Path | Owner | Scope & Responsibilities |
|---|---|---|
| `src/release_check/` | **Niclas (75%)** | Core engine, scanner, CLI, receipts, **`relate-db 1.5.0` backend port** (`execute()`/`cursor`), Relate-vs-memory parity |
| `queries/*.cypher`, `demo/` | **Niclas (75%)** | Six Cypher 25 decision queries, dialect parity with `relate-db 1.5.0`, and committed inspectable `.rl` demo store |
| `tests/` | **Niclas (75%)** | Unit/integration tests, Relate parity tests, receipt cross-check (Niki may add viewer/fixture tests on request) |
| `pyproject.toml`, `README.md`, `LICENSE` | **Niclas (75%)** | Packaging, docs, repo metadata, public release flip |
| Devpost, demo video, optional `verify.html` | **Niclas (75%)** | Devpost registration & submission, demo walkthrough recording, optional `verify.html` receipt cross-check |
| `fixture_repo/` | **Niki (25%)** | Narrative polish of `failing_release/` & `clean_release/`, plus a new **`hold_release/`** fixture |
| `viewer/index.html` | **Niki (25%)** | Zero-backend, zero-CDN, single-file offline report viewer working directly from `file://` |
| `SMOKE.md` | **Niki (25%)** | Clean-machine judge smoke run (Dec 9–10) covering both `--replay` and `relate-db 1.5.0` + `viewer/index.html` |
| `PROJECT_BRIEF.md` & frozen schemas | **Shared (both agree)** | Coordination plan, `release-manifest.json` contract, `release-check-report/1` JSON contract |

### Standing boundary rules
1. **Stay inside your folder ownership** unless we explicitly agree in a PR or chat. If Niki wants a manifest field or report field changed, open a short issue/message first — do not silently change `src/release_check/`.
2. **100% standalone Apache-2.0:** Zero external private imports, zero cloud/API calls, zero CDN `<script>`/`<link>` tags. Every artifact must run offline on a judge's laptop.
3. **LF line endings everywhere:** `.gitattributes` enforces `* text=auto eol=lf` because the scanner computes SHA-256 over raw file bytes on disk. Keep LF so digests match identically across Windows, macOS, and Linux.

---

## 4. Niclas's Workstream (Core 75%)

1. **Kickoff & Devpost registration (Dec 2):**
   - Register the team/project on Devpost.
   - Add Niki as a collaborator on `niclasj79/release-check` and hold the short kickoff sync.
2. **Port Relate backend to `relate-db 1.5.0` (target Dec 4–6; hard gate before Dec 9):**
   - Update `RelateGraphStore._seed_relate_sdk()` and `run_query()` in `src/release_check/graph.py` from `Connection.query()` to the `relate-db 1.5.0` `execute()` / `cursor` API (with clean `QueryResult` / `Record` normalization and `close()`).
   - Verify all six `queries/*.cypher` files execute natively against a real `.rl` file in `relate-db 1.5.0` (adjust Cypher dialect only if 1.5.0 rejects a clause, and keep memory evaluator in exact lockstep).
   - Include each query's full Cypher 25 source text (`cypher`) in `report["cypher_queries"]` so `viewer/index.html` can render the exact Cypher offline from `file://` (browsers block local `fetch()` on `file://`).
   - Run a **Relate-vs-memory parity diff** across `failing_release/`, `clean_release/`, and `hold_release/`: assert identical verdicts, `summary`, `blast_radius`, and per-check `hits` (rows, columns, sort order, and `path` arrays).
   - Add a `tests/` parity test that runs whenever `relate-db` is installed (keeping the clean error test when `relate-db` is absent).
3. **Real Git repo scanner + inspectable `.rl` store + MCP/CLI agent recipe (Dec 4–7):**
   - Add a `--from-git` mode (`scan` / `check`) that reads real `git log` commits, touched files, and live on-disk SHA-256s from any Git repository (optionally overlaid with a lightweight `release-policy.json` for findings, waivers, doc claims, test suites, and artifacts), so Release Check works on real repositories (including self-checking `release-check` itself) — not just static fixtures.
   - Commit a persistent, inspectable Relate `.rl` database under `demo/` (e.g., `demo/failing_release.rl`) so judges can immediately inspect the live graph with `relate --database` or `relate serve` (MCP).
   - Document a concise `relate serve` (MCP) / `relate` CLI agent walkthrough in `README.md` showing an AI coding agent querying the `.rl` graph live (*"Why is this release NO_GO? What changes if we revoke D-03?"*).
4. **Receipts & optional `verify.html` cross-check (Dec 6–8):**
   - Run `pytest` with `RELEASE_CHECK_VERIFY_HTML` pointed at a standalone `verify.html` to confirm browser receipt verification stays green.
5. **Devpost compliance pack, demo & submission (Dec 9–11):**
   - Review Niki's `SMOKE.md` and fix any cold-machine issues.
   - Ensure `README.md` includes a clear **Tool Stack Disclosure** (Relate capabilities, third-party libraries, and AI/agentic tools used) and setup instructions pointing to the persistent `.rl` store.
   - Record a crisp **1–2 minute** publicly accessible demo walkthrough (CLI + `.rl` Relate graph + `relate` MCP/CLI agent query + `viewer/index.html` + signed receipt verification).
   - Flip `niclasj79/release-check` public, add the required GitHub topic tag **`relate`**, and submit on Devpost by **Dec 11 18:00 CET** (hard cutoff **18:00 PST / Dec 12 03:00 CET**).

---

## 5. Niki's Workstream (Contributor 25%)

You can start immediately after cloning the repo — **zero dependency on the `relate-db 1.5.0` port** during build (use `--replay`).

### Deliverable 1: Enrich `fixture_repo/` + Add `hold_release/`
The two starter fixtures (`fixture_repo/failing_release/` and `fixture_repo/clean_release/`) already trigger all queries cleanly. Your goals:
1. **Polish the narrative** in `docs/security.md`, source files, commit messages, and claim/finding/decision titles so a hackathon judge grasps the release story in 30 seconds.
2. **Add a third fixture `fixture_repo/hold_release/`** that produces **`HOLD`** (CLI exit code `2`):
   - Zero `NO_GO` triggers (`unwaived_blockers: 0`, `artifact_provenance_drift: 0`).
   - At least one `HOLD` trigger (e.g., stale doc claim + superseded decision reference, and/or untested high-risk file) with realistic source files and `release-manifest.json`.
   - Remember: every file listed in `files` must exist on disk (its SHA-256 is computed live!), and `"@live"` can be used for `source_sha` / `input_sha256` whenever a fixture wants a clean match against the file on disk.

> **Important test compatibility guardrail (`tests/test_release_check.py`):**
> Existing tests pin specific IDs, paths, and counts in the two starter fixtures:
> - `failing_release/`: `release_id = "rel-2.4.0-rc1"`, `version = "2.4.0-rc1"`, `summary = {unwaived_blockers: 2, artifact_provenance_drift: 1, stale_doc_claims: 1, superseded_references: 1, untested_risk_surface: 1}`, `blast_radius = {commits: 2, files: 3, symbols: 5, doc_claims: 3, test_suites: 2, findings: 3, decisions: 3, artifacts: 1}`, blockers `{"F-01", "F-02"}`, drift on `src/crypto/signer.py`, stale `DC-01`, superseded `DC-02 -> D-01 <- D-02`, untested `src/payments/ledger.py`.
> - `clean_release/`: `verdict = "GO"`, `src/crypto/signer.py` listed under `artifacts[0].derived_from`, `doc_claims[0]` exists, and decision `D-01` exists (superseded by `D-02`).
>
> **How to stay green:** Enrich prose/code/messages freely while keeping those IDs, paths, and counts intact — **and run `pytest -q` before opening your PR**. If you want to expand entity counts in `failing_release/`, flag it in your PR so Niclas updates the test pins in lockstep.

### Deliverable 2: Static Single-File Viewer (`viewer/index.html`)
Build a zero-backend, zero-CDN, single-file `viewer/index.html` that opens directly from `file://` (double-click in Chrome, Firefox, Edge, or Safari):
- **Input:**
  - Drag-and-drop zone + file picker for any `report.json` (`schema: "release-check-report/1"`).
  - Built-in sample loader button(s) with embedded sample report(s) (e.g., `NO_GO` failing release — and optionally `HOLD` / `GO` toggles) so a judge sees it live in one click without hunting for files.
  - Nice-to-have (optional): if someone drops a signed `receipt.json` (`attestation_version: 1` wrapping `payload`), gracefully unwrap `envelope.payload` and show a badge with `signed_by` / `key_id` (while noting cryptographic verification is done via `release-check verify` or `verify.html`).
- **Required visual sections:**
  1. **Verdict banner:** Prominent color-coded **`GO`** (green), **`HOLD`** (amber), or **`NO_GO`** (red), displaying `release_id`, `version`, `backend`, `replay` badge, truncated + copyable `graph_digest`, and top-line issue counts.
  2. **Blast-radius summary cards:** Visual counts for `commits`, `files`, `symbols`, `doc_claims`, `test_suites`, `findings`, `decisions`, `artifacts`.
  3. **Expandable evidence cards for all 5 hazard checks:** Group by `NO_GO` vs `HOLD`, show count + severity badge, and render each hit's metadata plus its multi-hop `path` array (e.g., `Release:rel-2.4.0-rc1 → Commit:c-101 → File:src/auth/rate_limit.py → Finding:F-01`) as a clean visual node chain.
  4. **Collapsible Cypher query inspector:** List all 6 entries from `report.cypher_queries` with name, file path, `sha256` digest, and the full **Cypher 25 query text** (`cypher` field) shown in a clean collapsible code block so judges can read the exact multi-hop Cypher offline beside the evidence chains.
- **Hard offline constraint:** **Zero external network requests.** No `http://`, `https://`, Google Fonts, CDN `<script src>`, or remote CSS. Everything (HTML, CSS, JS) lives inside `viewer/index.html`. Zero console errors on load and interaction.

### Deliverable 3: Cold-Machine Judge Smoke (`SMOKE.md`, Dec 9–10)
After the Dec 8 integration merge (once Niclas's `relate-db 1.5.0` port and your fixtures + viewer are all on `main`), test from a **brand-new virtual environment** with zero pre-installed deps and commit a short `SMOKE.md` recording environment (OS, Python version, browser) and exact pass/fail for every step:

1. Create a fresh venv and install: `pip install -e ".[dev]"`
2. Run `pytest -q` → all tests pass (note whether `verify.html` test skipped or passed).
3. Replay path (`--replay`):
   - `release-check check fixture_repo/failing_release --replay --out report-failing.json --sign failing.receipt.json` → exit code `3` (`NO_GO`).
   - `release-check check fixture_repo/failing_release --replay --out report-failing2.json` → `report-failing.json` and `report-failing2.json` are **byte-identical**.
   - `release-check check fixture_repo/hold_release --replay --out report-hold.json` → exit code `2` (`HOLD`).
   - `release-check check fixture_repo/clean_release --replay --out report-clean.json` → exit code `0` (`GO`).
   - `release-check verify failing.receipt.json` → exit code `0` (`VALID`).
4. Live Relate path (`relate-db 1.5.0`):
   - `pip install relate-db`
   - `release-check check fixture_repo/failing_release --backend relate --db failing.rl --out report-failing-relate.json` → exit code `3` (`NO_GO`), `backend` is `"relate-sdk"`, and `verdict`, `summary`, `blast_radius`, and `checks` match `report-failing.json`.
   - `release-check check fixture_repo/hold_release --backend relate --db hold.rl --out report-hold-relate.json` → exit code `2` (`HOLD`), matches `report-hold.json`.
   - `release-check check fixture_repo/clean_release --backend relate --db clean.rl --out report-clean-relate.json` → exit code `0` (`GO`), matches `report-clean.json`.
   - `pytest -q` again with `relate-db` installed → parity tests pass.
5. Offline viewer:
   - Open `viewer/index.html` directly via `file://` in a desktop browser (with DevTools Console + Network tab open).
   - Confirm zero network requests and zero console errors.
   - Load `report-failing.json`, `report-hold.json`, and `report-clean.json` (plus the built-in sample) → all render cleanly with multi-hop path chains and Cypher digests.

---

## 6. Shared Interfaces & Frozen Contracts

Treat these schemas as **frozen** unless both Niclas and Niki agree to change them in a PR.

### 6.1 `release-manifest.json` (Input Contract)
Placed at the root of each fixture directory (`fixture_repo/<name>/release-manifest.json`):
- `release_id`, `version`, `created_at` (ISO-8601 UTC string)
- `files`: `[{path, risk_tier: "high"|"medium"|"low", symbols: [name, ...]}]` *(SHA-256 is computed live from actual file bytes on disk)*
- `commits`: `[{id, message, author, committed_at, files: [relpath, ...]}]`
- `findings`: `[{id, severity: "critical"|"high"|"medium"|"low", title, target_file, target_symbol}]`
- `decisions`: `[{id, title, decided_at, waives_findings: [finding_id], supersedes: [decision_id]}]`
- `doc_claims`: `[{id, doc_path, claim_text, verified_at, source_sha, targets: [file_path], references_decisions: [decision_id], superseded_by: null|claim_id}]` *(use `"@live"` for `source_sha` to bind to the first target's current on-disk SHA-256)*
- `test_suites`: `[{id, name, status: "passed"|"failed"|"skipped", covers: [file_path]}]`
- `artifacts`: `[{id, name, built_at, derived_from: [{file, input_sha256}]}]` *(use `"@live"` for `input_sha256` to bind cleanly to the file's current on-disk SHA-256)*

### 6.2 `report.json` (`schema: "release-check-report/1"` — Output Contract)
```json
{
  "schema": "release-check-report/1",
  "release_id": "rel-2.4.0-rc1",
  "version": "2.4.0-rc1",
  "backend": "memory",
  "replay": true,
  "verdict": "NO_GO",
  "graph_digest": "sha256:...",
  "summary": {
    "unwaived_blockers": 2,
    "artifact_provenance_drift": 1,
    "stale_doc_claims": 1,
    "superseded_references": 1,
    "untested_risk_surface": 1
  },
  "blast_radius": {
    "commits": 2,
    "files": 3,
    "symbols": 5,
    "doc_claims": 3,
    "test_suites": 2,
    "findings": 3,
    "decisions": 3,
    "artifacts": 1
  },
  "checks": {
    "unwaived_blockers": { "severity": "NO_GO", "count": 2, "hits": [] },
    "artifact_provenance_drift": { "severity": "NO_GO", "count": 1, "hits": [] },
    "stale_doc_claims": { "severity": "HOLD", "count": 1, "hits": [] },
    "superseded_references": { "severity": "HOLD", "count": 1, "hits": [] },
    "untested_risk_surface": { "severity": "HOLD", "count": 1, "hits": [] }
  },
  "cypher_queries": [
    {
      "name": "unwaived_blockers",
      "file": "queries/unwaived_blockers.cypher",
      "sha256": "sha256:...",
      "cypher": "// Query 1: ...\nMATCH ..."
    }
  ]
}
```

**Exact `hits[]` object fields per check** (for `viewer/index.html` rendering):

| Check Key | Severity | Fields on each hit object |
|---|---|---|
| `unwaived_blockers` | `NO_GO` | `finding_id`, `severity`, `title`, `file_path`, `commit_id`, `path` |
| `artifact_provenance_drift` | `NO_GO` | `artifact_id`, `artifact_name`, `file_path`, `artifact_input_sha256`, `current_file_sha256`, `path` |
| `stale_doc_claims` | `HOLD` | `claim_id`, `doc_path`, `claim_text`, `verified_at`, `file_path`, `commit_id`, `committed_at`, `path` |
| `superseded_references` | `HOLD` | `claim_id`, `doc_path`, `superseded_decision_id`, `superseded_decision_title`, `superseding_decision_id`, `superseding_decision_title`, `path` |
| `untested_risk_surface` | `HOLD` | `file_path`, `risk_tier`, `commit_id`, `path` |

*Notes:*
- `backend` is `"memory"`, `"relate-sdk"`, or `"relate-cli"`.
- Every `path` is an ordered array of `"Label:id"` strings (length ≥ 3) suitable for rendering as a visual hop chain.

### 6.3 CLI Exit Codes
- `0` → `GO` (all checks clear) or `verify` returned `VALID`
- `2` → `HOLD` (zero `NO_GO` findings, at least one `HOLD` finding)
- `3` → `NO_GO` (unwaived critical/high blocker or artifact provenance drift)
- `1` → CLI usage/runtime error or `verify` returned `INVALID`

---

## 7. Schedule & Checkpoints (Dec 2–11, 2026)

| Date | Milestone | Niclas | Niki | Sync? |
|---|---|---|---|---|
| **Tue Dec 2** | Kickoff & setup | Register on Devpost, add Niki as collaborator, share this brief | Clone repo, verify `pytest -q` and `--replay` run locally | **Sync #1 (15–20 min):** confirm access, viewer direction, questions |
| **Wed Dec 3 – Fri Dec 5** | Parallel build (Phase 1) | Lighter Dec 2–3; start `relate-db 1.5.0` port (`graph.py` + `queries/*.cypher`) Dec 4 | Enrich `fixture_repo/`, add `hold_release/`, open PR `niki/fixtures` | Async via PRs & chat |
| **Sat Dec 6 – Sun Dec 7** | Parallel build (Phase 2) | Finish `relate-db 1.5.0` port + Relate-vs-memory parity tests, merge to `main` | Build `viewer/index.html`, open PR `niki/viewer` | Async via PRs & chat |
| **Mon Dec 8** | Integration freeze | Merge all feature PRs into `main`, verify Relate 1.5.0 + `hold_release/` + viewer together | Review integrated `main` and confirm smoke checklist | **Sync #2 (15–20 min):** pre-smoke check & freeze |
| **Tue Dec 9 – Wed Dec 10** | Cold smoke & demo prep | Fix any smoke blockers, polish `README.md`, record demo, draft Devpost entry | Run clean-venv cold smoke (`--replay` + `relate-db` + `viewer/index.html`), PR `SMOKE.md` | Async (fast turnaround on any blocker) |
| **Thu Dec 11** | Ship | Final check on clean `main`, flip repo public, **submit on Devpost by 18:00 CET** *(hard cutoff 18:00 PST / Dec 12 03:00 CET)* | Quick final eyeball on Devpost entry if desired | Quick sign-off in chat |

---

## 8. Git Workflow & Local Setup

### Working together vs. separately
- **Separately (default):** Work asynchronously on feature branches inside your owned directories.
  - Branch naming: `niclas/<short-topic>` and `niki/<short-topic>` (e.g., `niclas/relate-150-port`, `niki/hold-fixture`, `niki/viewer`).
  - Open small, focused PRs into `main` so reviews take <5 minutes.
  - Run `pytest -q` before pushing or opening a PR. Never force-push `main`.
- **Together (2 short syncs + ad-hoc pings):**
  - **Sync #1 (Dec 2):** Repo setup check + align on `viewer/index.html` look & feel + fixture story.
  - **Sync #2 (Dec 8):** End-to-end walkthrough on `main` right before Niki's Dec 9–10 cold smoke.
  - **Escalation rule:** If either of us is blocked for >30 minutes on a contract question or a failing test outside our folder, ping in chat immediately instead of guessing.

### Local quickstart (copy-paste)

**macOS / Linux:**
```bash
git clone https://github.com/niclasj79/release-check.git
cd release-check
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
release-check check fixture_repo/failing_release --replay --out report-failing.json
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/niclasj79/release-check.git
cd release-check
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
pytest -q
release-check check fixture_repo/failing_release --replay --out report-failing.json
```

*(Generated `*.rl`, `report*.json`, and `*.receipt.json` files are already gitignored.)*
