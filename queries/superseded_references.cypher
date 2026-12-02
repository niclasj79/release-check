// Query 4: Superseded Decision References (HOLD)
// Finds active DocClaims citing any Decision that has been transitively
// superseded (1..16 hops) and traces the full chain to the active governing Decision.
MATCH (claim:DocClaim)-[:REFERENCES]->(old_dec:Decision)
WHERE NOT EXISTS {
  MATCH (:DocClaim)-[:SUPERSEDES]->(claim)
}
MATCH p = (new_dec:Decision)-[:SUPERSEDES*1..16]->(old_dec)
WHERE NOT EXISTS {
  MATCH (:Decision)-[:SUPERSEDES]->(new_dec)
}
RETURN DISTINCT
  claim.id AS claim_id,
  claim.doc_path AS doc_path,
  old_dec.id AS superseded_decision_id,
  old_dec.title AS superseded_decision_title,
  new_dec.id AS superseding_decision_id,
  new_dec.title AS superseding_decision_title,
  ['DocClaim:' + claim.id] + [n IN reverse(nodes(p)) | 'Decision:' + n.id] AS path
ORDER BY claim_id ASC, superseded_decision_id ASC, superseding_decision_id ASC;
