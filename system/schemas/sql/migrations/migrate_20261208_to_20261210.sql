-- Migration 20261208 -> 20261210: providers.transport (remote push
-- providers). The first providers whose code does not live on the server
-- (MG Android / Terrarium Android provider nodes) ingest by pushing
-- events and file uploads to the API; they have no server-side class to
-- import, and the heartbeat/due scheduler must never try to run one.
-- transport ('local' | 'push') records that. Existing rows default to
-- 'local' — byte-identical behavior for every pre-migration provider.
-- module/class stay NOT NULL and hold '' for push providers (additive
-- ALTER; no nullable flip on an existing column). Fresh seeds carry the
-- column directly at 20261210 (root schemas this commit).

BEGIN IMMEDIATE;

ALTER TABLE providers ADD COLUMN transport TEXT NOT NULL DEFAULT 'local';

UPDATE _schema_metadata
SET value = '20261210', updated_at = datetime('now')
WHERE key = 'version';

COMMIT;
