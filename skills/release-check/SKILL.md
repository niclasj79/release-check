---
name: release-check
description: Decide whether a release is shippable by asking Release Check (GO / HOLD / NO_GO) over MCP. Use before saying a release is ready, when explaining a blocker, or when asking "what if we revoked/waived X".
---

# Release Check for coding agents

Release Check gives a deterministic GO / HOLD / NO_GO verdict from one Relate `.rl` graph. No model is involved in the verdict. The MCP server is read-only: you cannot change the release through it.

## When to call each tool

- `release_check(target)`: first, and again after any change a human says they made. Report the verdict, the exit code (GO 0, HOLD 2, NO_GO 3) and any `UNKNOWN` evidence state or non-zero `review_count`.
- `explain(target, entity_id)`: when the verdict is HOLD or NO_GO, or the user asks why a finding, decision, file or artifact matters. Pass the id from the hazard hits.
- `what_if(target, revoke_decision | waive_finding | pass_suite | rebuild_artifact)`: when the user asks what would change if something were different. It rolls back and reports the file SHA-256 before and after. The answer is hypothetical.

## Rules

1. Never claim a release is shippable, ready or approved without a `GO` from `release_check` on the current `.rl` file. HOLD and NO_GO mean not shippable.
2. An evidence state of `UNKNOWN` means it was not checked. Say so; do not read it as a pass.
3. A `what_if` result is not a waiver. Never describe a hypothetical GO as a real one.
4. You cannot add or clear waivers or edit evidence. If a human decision is needed, say which decision id and stop.
5. If a tool returns an error, report the error. Do not guess a verdict.
