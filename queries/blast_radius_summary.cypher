// Query 6: Release Blast Radius Summary
// Aggregates reachable nodes across commits, files, symbols, doc claims,
// test suites, findings, decisions, and artifacts for the release.
MATCH (r:Release {id: $release_id})
OPTIONAL MATCH (r)-[:INCLUDES]->(c:Commit)
OPTIONAL MATCH (c)-[:TOUCHES]->(f:File)
OPTIONAL MATCH (f)-[:DEFINES]->(s:Symbol)
OPTIONAL MATCH (r)-[:BUILDS]->(a:Artifact)
RETURN
  r.id AS release_id,
  COUNT(DISTINCT c) AS commits,
  COUNT(DISTINCT f) AS files,
  COUNT(DISTINCT s) AS symbols,
  COUNT { MATCH (:DocClaim) } AS doc_claims,
  COUNT { MATCH (:TestSuite) } AS test_suites,
  COUNT { MATCH (:Finding) } AS findings,
  COUNT { MATCH (:Decision) } AS decisions,
  COUNT(DISTINCT a) AS artifacts;
