-- Migration 20261130 -> 20261201 (Project Studio §15.4): artifact_span_set's
-- membership must carry POSITIONS, not unique fragments — identical text
-- (e.g. docling's repeated `<!-- image -->` placeholders, form-letter
-- sentences) is ONE content-addressed fragment row occurring at many ords.
-- The 20261130 PK (artifact_uuid, content_version, fragment_id) silently
-- collapsed those memberships to their first occurrence. Recreate the table
-- keyed on the full membership tuple; stored memberships are re-derived by
-- the span backfill (same-day tables, zero consumers at migration time).
-- Fresh seeds carry the corrected PK directly at 20261201 (root schemas this
-- commit).

BEGIN IMMEDIATE;

DROP TABLE IF EXISTS artifact_span_set;

CREATE TABLE IF NOT EXISTS artifact_span_set (
    artifact_uuid   TEXT NOT NULL,
    content_version TEXT NOT NULL,
    fragment_id     TEXT NOT NULL,
    ord             INTEGER NOT NULL,
    abs_start       INTEGER NOT NULL,
    abs_end         INTEGER NOT NULL,
    PRIMARY KEY (artifact_uuid, content_version, fragment_id, ord)
);

UPDATE _schema_metadata
SET value = '20261201', updated_at = datetime('now')
WHERE key = 'version';

COMMIT;
