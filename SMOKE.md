# Judge smoke record

A cold run of the judge path on a clean checkout, recorded as it happened.

- **Date:** 2026-12-11, 20:36 to 20:45 CET
- **Source:** fresh `git clone https://github.com/niclasj79/release-check.git`, commit `53495e0`
- **Machine:** Windows 10, Python 3.12.10, new virtual environments created for this run, no cached project state
- **Result:** every step below passed. The checkout had 0 changed files afterwards.

## A. JUDGE.md path (`.[relate,sign]`)

```powershell
py -3.12 -m venv venv
venv\Scripts\python.exe -m pip install -e ".[relate,sign]"
venv\Scripts\python.exe judge_demo.py
```

`pip` installed `relate-db 1.5.0` (the pinned version). `judge_demo.py` exited `0`:

| Check | Result | Observed |
| --- | --- | --- |
| check failing_release.rl | PASS | exit=3 (expected 3); verdict='NO_GO', backend='relate-sdk' |
| check hold_release.rl | PASS | exit=2 (expected 2); verdict='HOLD', backend='relate-sdk' |
| check clean_release.rl | PASS | exit=0 (expected 0); verdict='GO', backend='relate-sdk' |
| what-if revoke D-03 | PASS | exit=3 (expected 3); verdict_before='GO', verdict_after='NO_GO', backend='relate-sdk' |
| rollback SHA-256 | PASS | before = after = `d9f4e5dd0037d7b4a757c78604900205ac9933d21432de5f396ce98233c54c7e` |

The console script gives the same exits: `release-check check demo/failing_release.rl` → 3, `demo/hold_release.rl` → 2, `demo/clean_release.rl` → 0.

## B. Full test suite (`.[relate,sign,dev]`)

```powershell
venv\Scripts\python.exe -m pip install -e ".[relate,sign,dev]"
venv\Scripts\python.exe -m pytest -q
```

`221 passed, 3 skipped in 54.93s`, exit `0`.

## C. Zero-dependency `--replay` (no `relate-db`)

```powershell
py -3.12 -m venv venv0
venv0\Scripts\python.exe -m pip install -e ".[dev]"
venv0\Scripts\release-check.exe check fixture_repo/failing_release --replay
```

`relate-db` was not installed in this environment (`import relate` fails, as intended). Exits: `fixture_repo/failing_release` → 3 (`NO_GO`, `backend=memory`), `fixture_repo/hold_release` → 2, `fixture_repo/clean_release` → 0.

Pointing `--replay` at a `.rl` file without `relate-db` stops with a clear message telling you to install `relate-db` or use `fixture_repo/`; that is the intended behaviour, since reading a `.rl` file needs Relate.

## D. Live viewer

`https://niclasj79.github.io/release-check/` returned HTTP 200 (487 KB, single file) and contains the **Simulate Tamper** control. It was also opened in Chrome after the last Pages deploy: the NO_GO sample shows "CI passed. Shipping blocked."

## E. Second cold run on Linux (2026-12-11)

A separate agent (Muse, cloud VM) ran the same path by hand from a fresh clone of `ec5d286`: Ubuntu, kernel 7.0.0, x86_64, Python 3.12.3. Later commits up to this record change docs only.

- `pip install -e ".[relate,sign]"` installed `relate-db` 1.5.0; `judge_demo.py` printed `Judge demo: PASS` with all five checks passing (rollback SHA-256 `d9f4e5dd…` before and after).
- `release-check check` on the three demo stores exited `3` / `2` / `0`.
- Full suite (`.[relate,sign,dev]`): **221 passed, 3 skipped** in 19.21 s.
- In a second environment with no `relate-db`, `check fixture_repo/failing_release --replay` exited `3` with the same digest prefix (`sha256:84ca5857e6267124…`) as the Relate run; the output matched the README sample.
- `release-check-mcp` answered `initialize` and listed exactly three tools: `release_check`, `explain`, `what_if`.
- `git status` showed no tracked file changed.

Its three doc notes (`python3` on Linux in JUDGE.md, the MCP tool names in the README, ignoring every venv) were fixed in `037c58b`.

## F. Relate 1.6.0 (2026-12-11)

`relate-db` 1.6.0 was installed over the pin in a fresh Windows venv at `53495e0`: `judge_demo.py` passed all five checks (same rollback SHA-256) and the full suite gave **221 passed, 3 skipped**. The `relate` extra still pins 1.5.0.

## Not covered by these runs

- macOS was not run by hand.
