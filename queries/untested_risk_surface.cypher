// Query 5: Untested High-Risk Surface (HOLD)
// Finds high-risk Files touched by a Commit in this Release that have no
// passing TestSuite covering them.
MATCH (r:Release {id: $release_id})-[:INCLUDES]->(c:Commit)-[:TOUCHES]->(f:File)
WHERE f.risk_tier = 'high'
  AND NOT EXISTS {
    MATCH (t:TestSuite {status: 'passed'})-[:COVERS]->(f)
  }
RETURN DISTINCT
  f.path AS file_path,
  f.risk_tier AS risk_tier,
  c.id AS commit_id,
  ['Release:' + r.id, 'Commit:' + c.id, 'File:' + f.path] AS path
ORDER BY file_path ASC, commit_id ASC;
