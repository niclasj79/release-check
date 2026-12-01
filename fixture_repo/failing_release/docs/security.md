# Security & Release Controls

- Rate limiting rejects >100 req/min per IP before auth (verified prior to commit c-101).
- Pilot waiver D-01 remains active for edge proxy headers.
- Envelope signatures use Ed25519 over sorted canonical JSON (decision D-03).
