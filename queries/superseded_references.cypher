// Query 4: Superseded Decision References (HOLD)
// Finds active DocClaims still citing an older Decision that has been
// superseded by a newer Decision.
MATCH (claim:DocClaim)-[:REFERENCES]->(old_dec:Decision)<-[:SUPERSEDES]-(new_dec:Decision)
WHERE NOT EXISTS {
  MATCH (:DocClaim)-[:SUPERSEDES]->(claim)
}
RETURN DISTINCT
  claim.id AS claim_id,
  claim.doc_path AS doc_path,
  old_dec.id AS superseded_decision_id,
  old_dec.title AS superseded_decision_title,
  new_dec.id AS superseding_decision_id,
  new_dec.title AS superseding_decision_title,
  ['DocClaim:' + claim.id, 'Decision:' + old_dec.id, 'Decision:' + new_dec.id] AS path
ORDER BY claim_id ASC, superseded_decision_id ASC, superseding_decision_id ASC;
