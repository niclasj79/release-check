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
| [npryce/adr-tools](https://github.com/npryce/adr-tools) | `b3279ba` | `doc/adr` | 9 | 0 (none in the repo) | `HOLD` (exit 2) | 13 high-risk files changed with no test results attached |
| [openrewrite/rewrite](https://github.com/openrewrite/rewrite) | `b4f25a7` | `doc/adr` | 17 | 0 | `HOLD` (exit 2) | 340 high-risk files changed with no test results attached |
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
