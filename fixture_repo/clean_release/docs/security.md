# Security & Release Controls

- Rate limiting canonicalizes the first client address and rejects >100 req/min before auth.
- Pilot waiver D-01 was revoked by D-02; header canonicalization resolves F-01 directly.
- Envelope signatures use Ed25519 over sorted canonical JSON (decision D-03).
