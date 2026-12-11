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

## Not covered by this run

- `relate-db 1.6.0` (released after the pin) was not tested. The `relate` extra pins `relate-db==1.5.0`, so `pip install -e ".[relate]"` installs 1.5.0 regardless.
- macOS and Linux were not run by hand here; CI runs the suite on Linux for every push.
