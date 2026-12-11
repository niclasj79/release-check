// Superseded reference evidence: one row per citing line and cited Decision.
// Direct successors are "replaced by" evidence; no transitive governing claim.
MATCH (claim:DocClaim)-[:REFERENCES]->(old_dec:Decision)
WHERE NOT EXISTS { MATCH (:DocClaim)-[:SUPERSEDES]->(claim) }
MATCH (new_dec:Decision)-[:SUPERSEDES]->(old_dec)
WITH claim, old_dec, new_dec ORDER BY new_dec.id ASC
WITH claim, old_dec, collect(new_dec) AS successors
WITH claim, old_dec, successors,
  [s IN coalesce(claim.section_references, []) WHERE s STARTS WITH old_dec.id + '§'] AS cited_sections,
  reduce(refs = [], successor IN successors | refs + coalesce(successor.section_references, [])) AS all_sections
WITH claim, old_dec, successors, cited_sections,
  [s IN all_sections WHERE s STARTS WITH old_dec.id + '§'] AS replacement_sections
WITH claim, old_dec, successors, cited_sections, replacement_sections,
  CASE
    WHEN coalesce(claim.historical,
      toLower(replace(coalesce(claim.doc_path, ''), '\\', '/')) =~ '(^|.*/)(changelog[^/]*|history[^/]*|[^/]*release[-_ ]?notes[^/]*)$'
      OR toLower(replace(coalesce(claim.doc_path, ''), '\\', '/')) =~ '(^|.*/)(archives?|changelogs?|release[-_ ]?notes)/.*'
      OR toLower(coalesce(claim.line_text, claim.claim_text, '')) =~ '(?s)(^|.*[^a-z0-9_])(superseded|replaced|historical|formerly)([^a-z0-9_].*|$)'
    ) THEN 'historical'
    WHEN size(cited_sections) > 0 THEN
      CASE WHEN any(s IN cited_sections WHERE s IN replacement_sections) THEN 'clause_match' ELSE 'clause_untouched' END
    WHEN size(successors) > 1 OR size(replacement_sections) > 0 THEN 'partial_review'
    ELSE 'superseded_single'
  END AS classification
RETURN
  claim.id AS claim_id,
  claim.doc_path AS doc_path,
  claim.line_number AS line_number,
  coalesce(claim.line_text, claim.claim_text, '') AS line_text,
  old_dec.id AS superseded_decision_id,
  old_dec.title AS superseded_decision_title,
  CASE WHEN size(successors) = 1 THEN successors[0].id ELSE '' END AS superseding_decision_id,
  CASE WHEN size(successors) = 1 THEN successors[0].title ELSE '' END AS superseding_decision_title,
  [successor IN successors | successor.id] AS replaced_by,
  [successor IN successors | successor.title] AS direct_successor_titles,
  cited_sections AS cited_sections,
  replacement_sections AS replacement_sections,
  classification AS classification,
  classification IN ['superseded_single', 'clause_match'] AS hold,
  CASE WHEN classification IN ['superseded_single', 'clause_match'] THEN 'HOLD' ELSE 'review candidate' END AS disposition,
  ['DocClaim:' + claim.id, 'Decision:' + old_dec.id] +
    CASE WHEN size(successors) = 1 THEN ['Decision:' + successors[0].id] ELSE [] END AS path
ORDER BY claim_id ASC, superseded_decision_id ASC;
