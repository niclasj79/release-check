# Superseded reference rule (pre-registered)

This rule was written before rerunning the checker on Relate. Supersession edges retain their existing newer-to-older direction.

Each hit is a citing line and cited ADR: preserve the document path, line number and exact line text. Classify a reference as `superseded_single` when there is exactly one direct successor, or `partial_review` when there are multiple direct successors or a successor body cites a section of the old ADR (for example `ADR-0227 §6`, or `§6` in the old ADR citation context).

Historical document paths (CHANGELOG*, HISTORY*, release notes, or an archive/changelog directory) and citing lines containing superseded, replaced, historical or formerly take precedence and are classified `historical`.

When a citing line names a section of the old ADR, compare it with sections named by direct successors. A matching section is `clause_match`. If no direct successor names that section, classify it `clause_untouched`.

Only non-historical `superseded_single` and `clause_match` hits contribute HOLD. All other classes are review candidates and contribute no HOLD. Other checks and exit semantics remain unchanged: GO exits 0, HOLD exits 2, NO_GO exits 3.

Report direct successors only as "replaced by". Preserve multi-hop chains solely as context, never as governing decisions. Do not infer topic or clause replacement from a transitive chain, and do not special-case repository paths or ADR identities.

Missing inputs must be reported as missing. Classification and verdicts are deterministic, with no LLM or new runtime dependency.

## Implementation notes (after pre-registration)

The evidence query returns a row per citing line and cited decision. `replaced_by` and `direct_successor_titles` contain only direct successors. The singular `superseding_decision_id` / `superseding_decision_title` compatibility fields contain the direct successor when unique, and an empty string when multiple successors make a singular replacement ambiguous. `context_chains` is bounded lineage context and never changes classification.

Explicit section references are normalized as ADR identifiers followed by a section mark and section number. ADR context lasts for a paragraph. An unqualified successor section mark uses its sole declared superseded ADR as context; multiple declared old ADRs leave an unqualified mark ambiguous. No topical inference is performed.

After the integration patch, `checks.superseded_references.hits` contains only HOLD evidence and `review_candidates` contains the other classifications. The check count and summary count include HOLD evidence only. `class_counts` includes both collections. A legacy policy claim without source-line metadata has a null line number; a fresh Markdown scan records the actual source line.

The scanner and verdict integration exceeds the lane's exclusive file ownership. The proposed changes, including obsolete transitive-test assertions, are in `out/relate/integration.patch` and remain unapplied unless the orchestrator authorizes them. See `out/relate/SUMMARY.md` for execution status. This worktree must not be presented as an integrated fix until that patch is applied and verified.
