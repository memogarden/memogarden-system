-- Migration 20261201 -> 20261208: transaction refs.billy external-ref
-- identity. One live Core Transaction per Billy transaction: `refs.billy`
-- is the Billy transactions.uid a belief snapshot drains from, so the
-- partial UNIQUE index makes a raced double-mint fail with
-- IntegrityError instead of silently duplicating the snapshot (the
-- idx_event_verdict_identity precedent). Scoped to live Transactions
-- (`type = 'Transaction' AND superseded_by IS NULL`) so superseded
-- snapshots do not block replacement and non-Transaction rows
-- short-circuit before `json_extract(data, ...)`. Existing rows carry no
-- refs.billy (the field is new), so the IS NOT NULL guard keeps every
-- pre-migration row out of the index — the CREATE alone cannot fail on
-- legacy data. Fresh seeds carry the index directly at 20261208 (root
-- schemas this commit).

BEGIN IMMEDIATE;

CREATE UNIQUE INDEX IF NOT EXISTS idx_entity_refs_billy
ON entity(json_extract(data, '$.refs.billy'))
WHERE type = 'Transaction'
  AND superseded_by IS NULL
  AND json_extract(data, '$.refs.billy') IS NOT NULL;

UPDATE _schema_metadata
SET value = '20261208', updated_at = datetime('now')
WHERE key = 'version';

COMMIT;
