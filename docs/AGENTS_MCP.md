# Release Check over MCP

`release-check-mcp` is a small stdio MCP server (JSON-RPC 2.0, newline-delimited, protocol `2025-06-18`, stdlib only). It lets a coding agent ask for the verdict and its reasons without being able to change the release.

## Tools

| Tool | Purpose |
|---|---|
| `release_check(target, policy?)` | Verdict, exit code, evidence states, hazard counts, review count. |
| `explain(target, entity_id)` | Why one entity (finding, decision, file, artifact) affects the verdict. |
| `what_if(target, revoke_decision? / waive_finding? / pass_suite? / rebuild_artifact?)` | Verdict before and after a hypothetical change, in a Relate transaction that always rolls back. Reports the `.rl` SHA-256 before and after. |

## Safety boundary

No tool writes the `.rl` file, adds or clears a waiver, or edits evidence. `what_if` is the only hypothetical; it rolls back, and the server refuses to answer if the file hash changed. This is stated in each tool description. A GO from `what_if` is not a real GO.

## Register in Claude Code

```
pip install -e .[relate]
claude mcp add release-check -- release-check-mcp
```

Without installing the console script: `claude mcp add release-check -- python -m release_check.mcp_server` (with `PYTHONPATH` set to `src`). Codex and other MCP clients use the same command over stdio. The agent instructions are in `skills/release-check/SKILL.md`.

## Sample transcript

Produced by running the test client (`tests/test_mcp_server.py`'s `Client`) against `demo/clean_release.rl`, from the repository root:

```
-> {"jsonrpc": "2.0", "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "demo", "version": "0"}}, "id": 1}
<- {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {"listChanged": false}}, "serverInfo": {"name": "release-check", "version": "0.1.0"}}}
-> {"jsonrpc": "2.0", "method": "notifications/initialized"}
-> tools/list ->
<- tools: release_check, explain, what_if
-> {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "release_check", "arguments": {"target": "demo/clean_release.rl"}}, "id": 3}
<- {
  "backend": "relate-sdk",
  "evidence_states": {
    "artifact_provenance_drift": "PASS",
    "stale_doc_claims": "PASS",
    "superseded_references": "PASS",
    "untested_risk_surface": "PASS",
    "unwaived_blockers": "PASS"
  },
  "exit_code": 0,
  "graph_digest": "sha256:c1347144b73863bd1282ae3ab1e4d5234d288a26492bb61fd7ca597d18e94e68",
  "hazards": {
    "artifact_provenance_drift": 0,
    "stale_doc_claims": 0,
    "superseded_references": 0,
    "untested_risk_surface": 0,
    "unwaived_blockers": 0
  },
  "not_checked": [],
  "release_id": "rel-2.4.0",
  "review_count": 0,
  "verdict": "GO"
}
-> {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "what_if", "arguments": {"target": "demo/clean_release.rl", "revoke_decision": "D-03"}}, "id": 4}
<- {
  "backend": "relate-sdk",
  "file_sha256_after": "d9f4e5dd0037d7b4a757c78604900205ac9933d21432de5f396ce98233c54c7e",
  "file_sha256_before": "d9f4e5dd0037d7b4a757c78604900205ac9933d21432de5f396ce98233c54c7e",
  "file_unchanged": true,
  "mutations": [
    {
      "op": "revoke_decision",
      "target": "D-03"
    }
  ],
  "note": "Hypothetical only. Nothing was written; this is not a real waiver or approval.",
  "release_id": "rel-2.4.0",
  "rolled_back": true,
  "summary_after": {
    "artifact_provenance_drift": 0,
    "stale_doc_claims": 0,
    "superseded_references": 1,
    "untested_risk_surface": 0,
    "unwaived_blockers": 1
  },
  "summary_before": {
    "artifact_provenance_drift": 0,
    "stale_doc_claims": 0,
    "superseded_references": 0,
    "untested_risk_surface": 0,
    "unwaived_blockers": 0
  },
  "summary_delta": {
    "artifact_provenance_drift": 0,
    "stale_doc_claims": 0,
    "superseded_references": 1,
    "untested_risk_surface": 0,
    "unwaived_blockers": 1
  },
  "verdict_after": "NO_GO",
  "verdict_before": "GO",
  "verdict_changed": true
}
```

Revoking decision `D-03` flips the clean release from GO to NO_GO in the simulation, while the file hash is identical before and after.

## Limits

- Only `.rl` targets (no release directories, git scans or JSON snapshots).
- One mutation of each kind per `what_if` call.
- `what_if` mutation counts come from the simulation's hazard summary; evidence states are reported by `release_check` only.
- No authentication: the server trusts the local process that starts it and reads any `.rl` path it is given.
