# Judge quick start
Live viewer: https://niclasj79.github.io/release-check/ — click **NO_GO RC1**, then **Simulate Tamper**.
From a checkout, run these install/run commands (Python >=3.11):
```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[relate,sign]"
.venv/bin/python judge_demo.py
```
On Windows, create the environment with `py -m venv .venv` and replace `.venv/bin/python` with `.venv\Scripts\python.exe`.
With that environment active, the demo command is `python judge_demo.py`.
Expected `check` exits: failing = `3` (`NO_GO`), hold = `2` (`HOLD`), clean = `0` (`GO`).
The what-if revokes `D-03`: `GO` -> `NO_GO` (exit `3`), then verifies unchanged file SHA-256 after rollback.
Those non-zero verdict exits are expected; the judge script exits `0` only when every check passes.
AI-tool disclosure: see README's **AI / agentic coding tools used during development** entry.
The receipt format originated in the author's prior TLDR-G work (disclosed in README).
