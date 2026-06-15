CREATE DATABASE IF NOT EXISTS otel;

CREATE TABLE IF NOT EXISTS otel.claude_raw_api_bodies
(
    DedupKey FixedString(64),
    IngestedAt DateTime64(3) DEFAULT now64(3),
    ModifiedAt DateTime64(3),
    FileName String,
    FilePath String,
    Kind LowCardinality(String),
    RequestOrBodyId String,
    Body String CODEC(ZSTD(3)),
    BodyBytes UInt64,
    BodySHA256 FixedString(64),
    ParsedOk UInt8,
    Model String DEFAULT '',
    RequestId String DEFAULT '',
    StopReason String DEFAULT '',
    QuerySource String DEFAULT ''
)
ENGINE = ReplacingMergeTree(IngestedAt)
PARTITION BY tuple()
ORDER BY DedupKey;

CREATE OR REPLACE VIEW otel.claude_raw_api_bodies_deduped AS
SELECT *
FROM otel.claude_raw_api_bodies FINAL;
