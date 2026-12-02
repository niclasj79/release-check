// Query 1: Unwaived Critical/High Blockers (NO_GO)
// Multi-hop traversal: Release -> Commit -> File <- Finding, excluding findings
// covered by an active (unsuperseded, non-expired) Decision -[:WAIVES]-> Finding.
MATCH (r:Release {id: $release_id})-[:INCLUDES]->(c:Commit)-[:TOUCHES]->(f:File)<-[:FLAGS]-(finding:Finding)
WHERE finding.severity IN ['critical', 'high']
  AND NOT EXISTS {
    MATCH (d:Decision)-[:WAIVES]->(finding)
    WHERE (d.expires_at IS NULL OR d.expires_at = '' OR d.expires_at >= r.created_at)
      AND NOT EXISTS {
        MATCH (:Decision)-[:SUPERSEDES]->(d)
      }
  }
RETURN DISTINCT
  finding.id AS finding_id,
  finding.severity AS severity,
  finding.title AS title,
  f.path AS file_path,
  c.id AS commit_id,
  ['Release:' + r.id, 'Commit:' + c.id, 'File:' + f.path, 'Finding:' + finding.id] AS path
ORDER BY severity ASC, finding_id ASC, file_path ASC, commit_id ASC;
