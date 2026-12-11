# Zero-config runs on six public repositories (2026-12-12)

Release Check run with no policy file, no SARIF and no JUnit on six public repositories that keep architecture decision records. Every run is listed, including the ones where the tool saw little. Each folder entry has the report (`<repo>.report.json`), the signed receipt (`<repo>.receipt.json`) and the Markdown summary (`<repo>.md`).

**Build:** release-check `53495e0` (source identical to `ef4b4b6`), relate-db 1.6.0, Windows 10, Python 3.12.
**Command (per repo):**

```
release-check check <repo> --from-git --adr-dir <adr folder> --format markdown \
  --out <repo>.report.json --sign <repo>.receipt.json --db <repo>.rl
```

`--from-git` scans the last 15 non-merge commits. Each receipt was signed with a fresh, discarded key, so `release-check verify <repo>.receipt.json` returns `valid_untrusted` (exit 2) for all six: the signature is valid, and there is no trust anchor.

## Results

| Repository | Commit | ADR folder | Decisions parsed | Supersession links found | Verdict | Why |
|---|---|---|---:|---:|---|---|
| [npryce/adr-tools](https://github.com/npryce/adr-tools) | `b3279ba` | `doc/adr` | 9 | 0 (none in the repo) | `HOLD` (exit 2) | 8 high-risk files changed (13 file-and-commit pairs) with no test results attached |
| [openrewrite/rewrite](https://github.com/openrewrite/rewrite) | `b4f25a7` | `doc/adr` | 17 | 0 | `HOLD` (exit 2) | 321 high-risk files changed (340 file-and-commit pairs) with no test results attached |
| [cljdoc/cljdoc](https://github.com/cljdoc/cljdoc) | `b384490` | `doc/adr` | 20 | 0 (1 missed, see below) | `GO` (exit 0) | no rule fired |
| [skupperproject/skupper](https://github.com/skupperproject/skupper) | `29c24d2` | `doc/adr` | 11 | 0 (1 missed, see below) | `GO` (exit 0) | no rule fired |
| [backstage/backstage](https://github.com/backstage/backstage) | `4718c2a` | `docs/architecture-decisions` | 0 (naming gap) | 0 | `HOLD` (exit 2) | 9 high-risk files changed with no test results attached |
| [thomvaill/log4brains](https://github.com/thomvaill/log4brains) | `17e3202` | `docs/adr` | 0 (naming gap) | 0 | `GO` (exit 0) | no rule fired |

Each run took 1.7 to 5.8 seconds (wall clock, three in parallel).

## What these runs show

- **Every verdict here comes from the untested-risk rule or from nothing.** With no SARIF and no JUnit, four of the five rules report `UNKNOWN` (evidence not supplied), which the report lists under "Evidence not checked". A `HOLD` means high-risk files changed and no test results were attached, so a person should look. A `GO` means no rule fired on the evidence that was present; on log4brains no rule had any evidence to check at all. This is why the CI setup passes `--sarif` and `--junit`.
- **No doc in these repos cites a replaced decision**, so the superseded-citation rule had nothing to flag where it could run. On Relate's own repository the same rule finds 584 citations (see the main README).

## Gaps these runs found (not fixed before the hackathon deadline)

1. **Supersession written as a Markdown link is missed.** The parser reads `Superseded by ADR-0015`. It misses `Superseded by [5. title](0005-title.md)`, the form adr-tools itself writes (skupper `0003`), and `Superseded by [ADR #0015](...)` (cljdoc `0014`). Both decisions show as active in the graph.
2. **Two file-naming styles yield zero decisions.** `adr001-title.md` (backstage) and date-prefixed names such as `20200924-title.md` (log4brains) are not recognized as decision records, even with `--adr-dir`.

Both are parser gaps, not rule gaps: once the decisions and links are in the graph, the same Cypher rules apply.

## Twelve recognizable repositories: graph, AI memory, Swedish-built (same night)

Same build and command, with no `--adr-dir` (folders auto-detected), JSON reports in [`recognizable/`](recognizable/). Alongside each run we counted, independently with `git log --no-merges -15 --name-only`, the files the last 15 commits touched and their languages, and compared that count with the report. Every mismatch was traced to its cause. All 13 receipts verify as `valid_untrusted`.

| Group | Repository | Commit | Verdict | Files in report / still on disk | Code symbols | Decisions | Untested high-risk: hits / unique files / deleted |
|---|---|---|---|---|---:|---:|---|
| Graph | [kuzudb/kuzu](https://github.com/kuzudb/kuzu) | `89f0263` | `HOLD` | 177 / 176 | 0 (C++) | 0 | 124 / 104 / 0 |
| Graph | [memgraph/memgraph](https://github.com/memgraph/memgraph) | `dd8267b` | `HOLD` | 294 / 210 | 151 (from 16 Python files; C++ not parsed) | 8 of 11 files | 111 / 100 / 25 |
| Graph | [apache/age](https://github.com/apache/age) | `2c8be68` | `HOLD` | 30 / 30 | 0 (C) | 0 | 17 / 8 / 0 |
| Graph | [neo4j/graph-data-science](https://github.com/neo4j/graph-data-science) | `76a1681` | `HOLD` | 62 / 61 | 0 (Java) | 0 | 97 / 59 / 1 |
| AI memory | [mem0ai/mem0](https://github.com/mem0ai/mem0) | `50d6f44` | `HOLD` | 121 / 121 | 546 | 0 | 19 / 19 / 0 |
| AI memory | [letta-ai/letta](https://github.com/letta-ai/letta) | `8816d3a` | `HOLD` | 1,156 / 9 | 0 | 0 | 11 / 10 / **10** |
| AI memory | [getzep/graphiti](https://github.com/getzep/graphiti) | `d34b01a` | `HOLD` | 372 / 343 | 1,561 | 0 | 8 / 8 / 1 |
| AI memory | [topoteretes/cognee](https://github.com/topoteretes/cognee) | `21d8e0f` | `HOLD` | 210 / 206 | 1,420 | 0 | 4 / 4 / 0 |
| Swedish-built | [spotify/luigi](https://github.com/spotify/luigi) | `7d1619c` | `GO` | 29 / 29 | 211 | 0 | 0 |
| Swedish-built | [klarna/ui](https://github.com/klarna/ui) | `0f44e47` | `GO` | 16 / 15 | 11 | 0 | 0 |
| Swedish-built | [erlang/otp](https://github.com/erlang/otp) (Ericsson) | `5e2d830` | `HOLD` | 114 / 114 | 0 (Erlang, C) | 0 | 28 / 21 / 0 |
| Search engine | [vespa-engine/vespa](https://github.com/vespa-engine/vespa) | `cfd26b1` | `HOLD` | 62 / 61 | 0 (Java, C++) | 0 | 58 / 53 / 1 |

backstage (Spotify) is in the first table. Runs took 4 to 13 seconds each, twelve in parallel.

### Gaps these runs found (not fixed before the deadline)

3. **Deleted files count as untested high-risk files.** letta archived its legacy server in one of the last 15 commits; all 10 files behind its `HOLD` no longer exist. The blast radius also counts deleted files (1,156 in the report, 9 still on disk). Same effect, smaller, on memgraph (25 of 100), graph-data-science, graphiti and vespa.
4. **The untested-risk count is file-and-commit pairs, but the report calls it files.** A file touched by three commits counts three times (graph-data-science: 97 hits, 59 files).
5. **Decision records that share a number collapse into one.** memgraph has three different decisions numbered `005` (multi-tenant RBAC, query memory tracking, USearch); the graph keeps only USearch, so two decisions disappear without a warning.
6. **Code symbols are read only for Python, Rust and TypeScript/JavaScript** (already stated in the README's limitations): C, C++, Java and Erlang repos show 0 symbols, and their files are tracked by path and SHA-256 only.

7. **Auto-detection looks in five folders only:** `docs/adr`, `docs/adrs`, `docs/decisions`, `adr`, `adrs`, top level of each. Without `--adr-dir`, adr-tools' own default `doc/adr` (adr-tools, cljdoc, skupper, openrewrite) and `docs/architecture-decisions` (backstage) give 0 decisions. memgraph's `ADRs/` was found only because Windows ignores letter case in folder names; on Linux it would be missed.

### Release Check on its own repository

Run at `c2b4403`, last 15 commits. Zero-config: `HOLD` (exit 2), 37 files, 30 symbols, 0 decisions (the repo keeps no decision records); the one hit is `src/release_check/graph.py`, high risk, with no test results attached. With [`examples/self-check-policy.json`](../../examples/self-check-policy.json), which declares the two test suites, two decisions, two doc claims and the build artifact: `GO` (exit 0), with four rules `PASS` and `unwaived_blockers` `UNKNOWN` because no SARIF scan was attached. The policy run is pinned by `tests/test_release_check.py`; CI runs the demos, not this self-check.

What held up: commit and file discovery matched the independent count on every repo once deleted files are accounted for, memgraph's root-level `ADRs/` folder was found without `--adr-dir`, and every report and receipt was produced without an error.
