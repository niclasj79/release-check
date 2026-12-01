// Query 2: Artifact Provenance Drift (NO_GO)
// Finds release build artifacts whose recorded input_sha256 no longer matches
// the current SHA-256 of the source File they derive from.
MATCH (r:Release {id: $release_id})-[:BUILDS]->(a:Artifact)-[dep:DERIVES_FROM]->(f:File)
WHERE dep.input_sha256 <> f.sha256
RETURN DISTINCT
  a.id AS artifact_id,
  a.name AS artifact_name,
  f.path AS file_path,
  dep.input_sha256 AS artifact_input_sha256,
  f.sha256 AS current_file_sha256,
  ['Release:' + r.id, 'Artifact:' + a.id, 'File:' + f.path] AS path
ORDER BY artifact_id ASC, file_path ASC;
