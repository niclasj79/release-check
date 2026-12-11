# Relate rerun with the corrected supersession rule (observed results)

Checkout: `C:\tmp\relate-78e218e`, HEAD `78e218e2228e38e202492aa106f29bfcd07b6637`, tag `v1.5.0` present.
Rule: `docs/SUPERSESSION_RULE.md` (pre-registered before the run). Test suite: 58 passed, 3 skipped.

## Command (from `C:\tmp\rc-l1-claim`, Git Bash)

    PYTHONPATH=/c/tmp/rc-l1-claim/src PATH="/c/tmp/demo-bin:$PATH" /c/tmp/rc-venv/Scripts/python -X utf8 -m release_check.cli check /c/tmp/relate-78e218e --from-git --since v1.5.0 --format json --db out/relate/full.rl --out out/relate/report.json --export-proof out/relate/proof.rl --sign out/relate/viewer_sample.json

Exit code 2 (HOLD). Wall time: 10462 ms (`date +%s%N` around the command, includes ingest, .rl write, proof export and signing).

## Counts (report.json, checks.superseded_references; per citation = one citing line and one cited ADR)

| Class | Citations | Raises HOLD |
|---|---|---|
| superseded_single | 216 | yes |
| clause_match | 70 | yes |
| partial_review | 255 | no (review candidate) |
| clause_untouched | 38 | no (review candidate) |
| historical | 5 | no (review candidate) |
| total | 584 | 286 HOLD, 298 review |

584 citations of superseded decisions (286 likely conflicts, 298 review candidates). Citations are not lines: one line can cite several superseded ADRs. Distinct citing lines (doc_path + line_number) measured from the saved report (sha256 `aa64d6bf00f3606de3911a7286b72f55707cd7ac2a842fd698301d4ae6bef75e`), command from the report's directory:

    python -c "import json;s=json.load(open('relate-report.json'))['checks']['superseded_references'];f=lambda h:{(x['doc_path'],x['line_number']) for x in h};print(len(f(s['hits']+s['review_candidates'])),len(f(s['hits'])),len(f(s['review_candidates'])))"

Output `527 263 280`: 527 distinct citing lines in total, 263 among the likely conflicts, 280 among the review candidates.

Verdict HOLD. Summary: superseded_references 286, untested_risk_surface 215, stale_doc_claims 0, unwaived_blockers 0, artifact_provenance_drift 0.
Previous sample in the viewer (old rule) showed 453 superseded hits.

## Size and graph (os.path.getsize; node/edge counts via ReleaseGraph.from_relate_db)

| Artifact | Bytes | Nodes | Edges |
|---|---|---|---|
| out/relate/full.rl | 5541888 | 5532 | 5667 |
| out/relate/proof.rl | 1191936 | 888 | 1014 |

Reduction in bytes: 78.49% (1 - 1191936/5541888). Proof export line: "888/5532 nodes, 1014/5667 edges, -83.0%, verified HOLD parity".

## Spot-checks (observed, not tuned)

- AGENTS.md lines 219, 739, 783 citing ADR-0046: `partial_review`, no HOLD (three direct successors ADR-0047, ADR-0070, ADR-0116). As expected.
- docs/datasets.md lines 696, 881 citing ADR-0046: `partial_review`, no HOLD.
- AGENTS.md line 798 citing ADR-0071: classified `partial_review`, NOT HOLD. This disagrees with the expectation. Single direct successor ADR-0512, but ADR-0512's body says "ADR-0071 §4 ... is superseded by this ADR", so under the pre-registered rule (successor text cites the old ADR with a section mark) the replacement is clause-scoped (§4) and the citing line names no section. The rule cannot tell whether line 798 touches §4; it stays a review candidate. No code was special-cased.

## Viewer sample

`out/relate/viewer_sample.json` is the signed envelope (same keys as the viewer's embedded "relate" sample: attestation_version, key_id, payload, payload_hash, payload_type, public_key, signature, signed_at, signed_by; payload keys unchanged). It is 1101252 bytes against 242782 for the old sample because the payload now also carries review_candidates and context chains. signed_by is the key fingerprint (old sample used release-check-ci@demo).
