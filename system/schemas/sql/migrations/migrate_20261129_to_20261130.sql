-- Migration 20261129 -> 20261130 (Project Studio §15 artifact spans): the
-- canonical span tables for the Artifact Handler flow (handler computes,
-- api bridge persists — the main service stores but does not chunk).
-- Additive; trivially empty at zero production deltas. Fresh seeds carry
-- them directly at 20261130 (root schemas this commit). See core.sql
-- §ARTIFACT SPANS.

BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS artifact_fragment (
    artifact_uuid TEXT NOT NULL,
    fragment_id   TEXT NOT NULL,
    content       TEXT NOT NULL,
    block_hash    TEXT NOT NULL,
    block_type    TEXT NOT NULL,
    start_char    INTEGER NOT NULL,
    end_char      INTEGER NOT NULL,
    PRIMARY KEY (artifact_uuid, fragment_id)
);

CREATE TABLE IF NOT EXISTS artifact_span_set (
    artifact_uuid   TEXT NOT NULL,
    content_version TEXT NOT NULL,
    fragment_id     TEXT NOT NULL,
    ord             INTEGER NOT NULL,
    abs_start       INTEGER NOT NULL,
    abs_end         INTEGER NOT NULL,
    PRIMARY KEY (artifact_uuid, content_version, fragment_id)
);

CREATE TABLE IF NOT EXISTS artifact_span_status (
    artifact_uuid   TEXT NOT NULL,
    content_version TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('pending', 'ok', 'failed')),
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (artifact_uuid, content_version)
);

UPDATE _schema_metadata
SET value = '20261130', updated_at = datetime('now')
WHERE key = 'version';

COMMIT;
