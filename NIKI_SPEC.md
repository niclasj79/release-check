# Release Check — Contributor Spec (Boxed 25% Scope)

**Boundary rule:** This repository (`release-check`) is 100% standalone Apache-2.0. You need **zero access** to any private repository, no API keys, no backend server, and no cloud account to complete every deliverable below.

## What Is Already Built (Core 75%)

- Typed graph model and scanner (`src/release_check/scanner.py`) reading a release manifest + repo files into a Relate `.rl` graph.
- Relate adapter (`src/release_check/graph.py`) supporting native `relate-db` / `relate` CLI `.rl` execution, Cypher 25 seed export (`--cypher-out`), and deterministic in-process `--replay`.
- Six Cypher 25 decision queries (`queries/*.cypher`).
- Verdict engine (`src/release_check/verdict.py`) producing schema-pinned `report.json` (`schema: "release-check-report/1"`).
- Standalone Ed25519 signed receipt emitter and verifier (`src/release_check/receipt.py`) compatible with `verify.html`.
- CLI (`src/release_check/cli.py`) and starter fixtures (`fixture_repo/failing_release/` and `fixture_repo/clean_release/`).

## Your Three Deliverables (25% Scope)

### 1. Enrich `fixture_repo/` (Real-World Polish)

The two starter fixtures (`fixture_repo/failing_release/` and `fixture_repo/clean_release/`) already trigger every query cleanly. You may enrich their copy, add a third `hold_release/` fixture (zero `NO_GO` blockers, only `HOLD` findings like stale docs + superseded decision), and make the narrative instantly legible to a hackathon judge in 30 seconds.

**Manifest contract (`release-manifest.json` inside each fixture directory):**
- `release_id`, `version`, `created_at`
- `commits`: `[{id, message, author, committed_at, files: [relpath, ...]}]`
- `files`: `[{path, risk_tier: "high"|"medium"|"low", symbols: [name, ...]}]` (SHA-256 is computed live from the actual file bytes on disk!)
- `doc_claims`: `[{id, doc_path, claim_text, verified_at, source_sha, targets: [file_path], references_decisions: [decision_id], superseded_by: null|claim_id}]`
- `test_suites`: `[{id, name, status: "passed"|"failed"|"skipped", covers: [file_path]}]`
- `findings`: `[{id, severity: "critical"|"high"|"medium"|"low", title, target_file, target_symbol}]`
- `decisions`: `[{id, title, decided_at, waives_findings: [finding_id], supersedes: [decision_id]}]`
- `artifacts`: `[{id, name, built_at, derived_from: [{file, input_sha256}]}]`

### 2. Static Single-File Viewer (`viewer/index.html`)

Build a zero-backend, zero-CDN, single-file `viewer/index.html` that works directly from `file://` (double-click in any browser):
- Drop or select any `report.json` (plus a built-in button to load a sample embedded report).
- Render:
  1. Prominent verdict banner: green **`GO`**, amber **`HOLD`**, or red **`NO_GO`**, with `release_id`, `graph_digest`, and counts.
  2. Interactive blast-radius summary cards (commits, files, symbols, doc claims, findings, tests, artifacts).
  3. Expandable evidence cards for each of the 5 hazard checks, rendering the exact multi-hop `path` array (e.g., `Release -> Commit -> File <- Finding`) as a clean visual chain.
  4. Collapsible Cypher query inspector showing each query's filename and SHA-256 digest from `report.cypher_queries`.
- **No external network calls** (`http://`, `https://`, `<script src>` forbidden) so it works offline on any judge's laptop.

### 3. Cold-Machine Judge Smoke (Dec 9–10)

Run on a clean virtual environment (no pre-installed repo deps) and record pass/fail in a short `SMOKE.md`:
1. `python -m venv .venv && .venv/Scripts/activate` (or `source .venv/bin/activate`)
2. `pip install -e ".[dev]"`
3. `pytest -q` -> all tests pass.
4. `release-check check fixture_repo/failing_release --replay --out failing.json --sign failing.receipt.json` -> exit code `3` (`NO_GO`).
5. `release-check check fixture_repo/failing_release --replay --out failing2.json` -> `failing.json` and `failing2.json` are byte-identical.
6. `release-check check fixture_repo/clean_release --replay --out clean.json` -> exit code `0` (`GO`).
7. `release-check verify failing.receipt.json` -> exit code `0` (`VALID`).
8. Open `viewer/index.html` from `file://` and load `failing.json` and `clean.json` -> both render cleanly with zero console errors.

## Pinned `report.json` Schema (`release-check-report/1`)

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
    "unwaived_blockers": { "severity": "NO_GO", "count": 2, "hits": [ { "finding_id": "...", "path": ["..."] } ] },
    "artifact_provenance_drift": { "severity": "NO_GO", "count": 1, "hits": [] },
    "stale_doc_claims": { "severity": "HOLD", "count": 1, "hits": [] },
    "superseded_references": { "severity": "HOLD", "count": 1, "hits": [] },
    "untested_risk_surface": { "severity": "HOLD", "count": 1, "hits": [] }
  },
  "cypher_queries": [
    { "name": "unwaived_blockers", "file": "queries/unwaived_blockers.cypher", "sha256": "sha256:..." }
  ]
}
```
