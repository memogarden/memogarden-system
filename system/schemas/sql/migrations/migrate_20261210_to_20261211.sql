-- Migration 20261210 -> 20261211: enrollments — the durable pending-
-- app-enrollment store (RFC-018). A linking app submits an
-- unauthenticated registration request; the row sits inert in the
-- review queue until the operator approves (which mints the provider
-- row and API key separately), rejects, or the pending TTL expires it.
-- Same discipline as provider_runs: infrastructure table, deliberately
-- OUTSIDE the entity/delta machinery — an unauthenticated app can only
-- add review-queue rows, never mint or escalate. Purely additive (new
-- table + index; no existing object touched). Fresh seeds carry the
-- table directly at 20261211 (root schemas this commit).

BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS enrollments (
    id TEXT PRIMARY KEY,                      -- plain uuid (infra table, provider_runs precedent)
    provider_name TEXT NOT NULL,              -- requested slug ^[a-z][a-z0-9_-]{0,63}$
    display_name TEXT,                        -- human device/app label from the request
    device_fingerprint TEXT,                  -- app-supplied, informational
    status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected','expired','claimed')),
    requested JSON NOT NULL,                  -- {capabilities:[], provider_capabilities:[], scope_grants:[]}
    approved JSON,                            -- the minted set (null until decided)
    decided_at TEXT,
    decided_by TEXT,                          -- operator user id
    expires_at TEXT NOT NULL,                 -- pending TTL
    claim_token_hash TEXT,                    -- hash of the completion token (single-show key delivery)
    claim_expires_at TEXT,                    -- approved-but-unclaimed TTL
    api_key_id TEXT,                          -- minted key link (set at approval)
    source_ip TEXT,                           -- intake forensics
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_enrollments_status ON enrollments(status, created_at);

UPDATE _schema_metadata
SET value = '20261211', updated_at = datetime('now')
WHERE key = 'version';

COMMIT;
