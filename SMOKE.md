# Judge smoke record

Date: `2026-12-11` (`Get-Date -Format yyyy-MM-dd`).
Base commit: `48317b8` (`git rev-parse --short HEAD`), with uncommitted lane changes.
Worktree: `C:\tmp\rc-l7-hygiene` (`Get-Location`).

**BLOCKED:** the prescribed Python launcher's base interpreter is inaccessible.
These are real attempts from this worktree; no test pass or cold-install success is claimed.

## Prescribed environment

```powershell
$env:PYTHONPATH='C:\tmp\rc-l7-hygiene\src'
& 'C:\tmp\rc-venv\Scripts\python.exe' -m pytest -q -p no:cacheprovider --basetemp=C:\tmp\rc-l7-hygiene\.pt
```
Result: process exit `1`; pytest did not start:
```text
Unable to create process using '"C:\Users\nicla\AppData\Local\Programs\Python\Python312\python.exe" -m pytest -q -p no:cacheprovider --basetemp=C:\tmp\rc-l7-hygiene\.pt'
```

## Dependency compatibility and fresh smoke environment

```powershell
& 'C:\tmp\rc-venv\Scripts\python.exe' -m venv .venv16
& 'C:\tmp\rc-venv\Scripts\python.exe' -m venv .venv-smoke
& 'C:\tmp\rc-venv\Scripts\python.exe' judge_demo.py
```
Observed output:
```text
Unable to create process using '"C:\Users\nicla\AppData\Local\Programs\Python\Python312\python.exe" -m venv .venv16'
Unable to create process using '"C:\Users\nicla\AppData\Local\Programs\Python\Python312\python.exe" -m venv .venv-smoke'
Unable to create process using '"C:\Users\nicla\AppData\Local\Programs\Python\Python312\python.exe" judge_demo.py'
```
Direct interpreter diagnosis (`& 'C:\Users\nicla\AppData\Local\Programs\Python\Python312\python.exe' --version`): `Program 'python.exe' failed to run: Access is denied`.
Neither fresh environment was created. Dependency installation was therefore not reached;
network access and compatibility were not established. The exact `relate-db==1.5.0` pin is retained;
the requested `relate-db==1.6.0` experiment and fresh-environment demo/suite remain pending.

## Rerun after interpreter access is restored

```powershell
& 'C:\tmp\rc-venv\Scripts\python.exe' -m venv .venv16
& '.\.venv16\Scripts\python.exe' -m pip install relate-db==1.6.0 cryptography pytest
$env:PYTHONPATH='C:\tmp\rc-l7-hygiene\src'
& '.\.venv16\Scripts\python.exe' -m pytest -q -p no:cacheprovider --basetemp=C:\tmp\rc-l7-hygiene\.pt
# Widen the relate extra only if that suite passes; then remove .venv16.
& 'C:\tmp\rc-venv\Scripts\python.exe' -m venv .venv-smoke
& '.\.venv-smoke\Scripts\python.exe' -m pip install -e ".[relate,sign,dev]"
& '.\.venv-smoke\Scripts\python.exe' judge_demo.py
& '.\.venv-smoke\Scripts\python.exe' -m pytest -q -p no:cacheprovider --basetemp=C:\tmp\rc-l7-hygiene\.pt
```

Static validation: `git diff --check` completed successfully without diagnostics.
This record supersedes the older smoke claims; viewer/browser checks were not rerun here.
