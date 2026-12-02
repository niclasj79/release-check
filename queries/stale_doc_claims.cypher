// Query 3: Stale Documentation Claims (HOLD)
// Finds active (unsuperseded) DocClaims whose target File was touched by a
// Commit in this Release after the claim was verified or with a changed SHA-256.
MATCH (r:Release {id: $release_id})-[:INCLUDES]->(c:Commit)-[:TOUCHES]->(f:File)<-[doc:DOCUMENTS]-(claim:DocClaim)
WHERE NOT EXISTS {
    MATCH (:DocClaim)-[:SUPERSEDES]->(claim)
  }
  AND (
    c.committed_at > claim.verified_at
    OR (coalesce(doc.source_sha, claim.source_sha, '') <> '' AND coalesce(doc.source_sha, claim.source_sha) <> f.sha256)
  )
RETURN DISTINCT
  claim.id AS claim_id,
  claim.doc_path AS doc_path,
  claim.claim_text AS claim_text,
  claim.verified_at AS verified_at,
  f.path AS file_path,
  c.id AS commit_id,
  c.committed_at AS committed_at,
  ['DocClaim:' + claim.id, 'File:' + f.path, 'Commit:' + c.id, 'Release:' + r.id] AS path
ORDER BY claim_id ASC, file_path ASC, commit_id ASC;
