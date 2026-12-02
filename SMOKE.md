# Cold-Environment Judge Smoke Record

Verified from a brand-new virtual environment with zero pre-installed dependencies on **2026-12-02**.

- **OS:** Windows 11 (PowerShell)
- **Python:** `3.12.10`
- **Relate SDK:** `relate-db 1.5.0`
- **Relate CLI:** `relate v1.5.0` (SHA-256 verified release binary)
- **Browser:** Google Chrome (headless `file://` inspection) · Node `v24.14.1`

---

## 1. Cold Virtual Environment (Zero `relate-db`, Deterministic `--replay`)

| Step | Command | Result |
|---|---|---|
| Fresh install | `pip install -e ".[dev]"` | **PASS** |
| Test suite (cold) | `pytest tests -q` | **PASS** — `21 passed, 4 skipped` (3.53 s) |
| Failing fixture (`NO_GO`) | `release-check check fixture_repo/failing_release --replay --out r1.json --sign fail.receipt.json` | **PASS** — exit `3` (`NO_GO`) |
| Byte-identical replay | `release-check check fixture_repo/failing_release --replay --out r2.json` | **PASS** — `SHA-256(r1.json) == SHA-256(r2.json)` |
| Hold fixture (`HOLD`, 3-hop) | `release-check check fixture_repo/hold_release --replay --out r-hold.json` | **PASS** — exit `2` (`HOLD`) |
| Clean fixture (`GO`) | `release-check check fixture_repo/clean_release --replay --out r-clean.json` | **PASS** — exit `0` (`GO`) |
| Offline receipt verification | `release-check verify fail.receipt.json` | **PASS** — exit `0` (`Attestation: VALID`) |

---

## 2. Live Relate Backend (`pip install relate-db` → `relate-db 1.5.0`)

| Step | Command | Result |
|---|---|---|
| Test suite (`relate-db`) | `pytest tests -q` | **PASS** — `23 passed, 2 skipped` (5.08 s); `24 passed, 1 skipped` with external `verify.html` (the 1 skipped test specifically asserts fail-loud behavior when `relate-db` is absent, covered in Phase 1) |
| Committed `.rl` (`NO_GO`, read-only) | `release-check check demo/failing_release.rl` | **PASS** — exit `3` (`NO_GO`), `backend=relate-sdk`, 0 disk bytes modified |
| Committed `.rl` (`HOLD`, read-only) | `release-check check demo/hold_release.rl` | **PASS** — exit `2` (`HOLD`), 3-hop chain `DC-02 -> D-01 -> D-02 -> D-04`, 0 disk bytes modified |
| Committed `.rl` (`GO`, read-only) | `release-check check demo/clean_release.rl` | **PASS** — exit `0` (`GO`), 0 disk bytes modified |
| Transactional counterfactual | `release-check what-if demo/clean_release.rl --revoke-decision D-03` | **PASS** — exit `3` (`GO -> NO_GO`), rolled back cleanly, 0 disk bytes modified |
| Cross-release diff | `release-check diff demo/failing_release.rl demo/hold_release.rl` | **PASS** — `NO_GO -> HOLD` (`unwaived_blockers: 2 -> 0`, `artifact_provenance_drift: 1 -> 0`) |
| Zero-config real repo | `release-check check <relate-repo> --from-git --since v1.5.0 --backend relate` | **PASS** — 35 commits, 682 real ADRs, 149 docs, 511 files, 1,693 symbols, 453 superseded ADR refs (89 ≥3-hop chains) in ~18.7 s |
| Minimal proof `.rl` export | `release-check check relate-zeroconfig.rl --export-proof relate-proof.rl` | **PASS** — shrank 3,071 → 440 nodes & 4,194 → 835 edges (`-82.5%`, 1.93 MB → 369 KB) with verified exact `HOLD` parity |
| Time-bounded waiver expiry | `Decision.expires_at < Release.created_at` (Relate + memory parity) | **PASS** — expired waiver surfaces finding as `NO_GO` and reports expiry in `explain`; future `valid_until` keeps waiver active (`GO`) |
| Zero-config JUnit self-check | `pytest tests -q --junitxml=self.xml` → `release-check check . --from-git --junit self.xml --backend relate` | **PASS** — exit `0` (`GO`) |

---

## 3. Standalone Offline Viewer (`viewer/index.html` via `file://`)

| Check | Result |
|---|---|
| External network requests | **PASS** — `0` requests (zero CDNs, zero Google Fonts, zero `fetch()`) |
| Browser console / page errors | **PASS** — `0` errors |
| Built-in signed samples (`NO_GO`, `HOLD` 3-hop, `GO`, `relatedb/relate` 682-ADR) | **PASS** — all 4 render cleanly and pass live WebCrypto Ed25519 verification (`CRYPTOGRAPHICALLY VERIFIED (Ed25519)`) |
| 1-click `Simulate Tamper` + `Restore Valid Receipt` | **PASS** — immediately flips to `TAMPERED — VERIFICATION FAILED` (`SHA-256 Payload ✗`, `Key Fingerprint ✓`, `Ed25519 Header Sig ✓`) with Expected vs Actual hash diff, and restores cleanly |
| Responsive layout (1440px desktop 2× & 390px mobile) | **PASS** — `scrollWidth === innerWidth` (`390 === 390`) on mobile, zero horizontal overflow |
| Bidirectional SVG graph & Cypher 25 inspector | **PASS** — card hover/pin illuminates dashed multi-hop path; clicking SVG node `Decision:D-04` filters cards to 1; `View Cypher` jumps to matching query tab |
