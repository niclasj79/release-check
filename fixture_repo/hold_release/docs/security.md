# Security & Release Controls (v2.4.0-rc2 — Pending Review)

- Rate limiting rejects >100 req/min per IP before auth (pending re-verification after header canonicalization in `c-151`).
- Pilot waiver D-01 remains documented for edge proxy headers *(stale — superseded transitively by D-02 → D-04)*.
- Envelope signatures use Ed25519 over sorted canonical JSON (decision D-03).
