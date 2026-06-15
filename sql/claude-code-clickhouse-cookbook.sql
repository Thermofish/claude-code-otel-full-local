-- Claude Code ClickHouse query cookbook
-- Run from Grafana Explore with the ClickHouse data source, or with:
--   curl 'http://127.0.0.1:8123/?database=otel' --data-binary @sql/claude-code-clickhouse-cookbook.sql

-- Event counts by type
SELECT if(LogAttributes['event.name'] != '', LogAttributes['event.name'], if(EventName != '', EventName, Body)) AS event_name,
       count() AS events
FROM otel_logs
WHERE ServiceName = 'claude-code'
  AND Timestamp >= now() - INTERVAL 24 HOUR
GROUP BY event_name
ORDER BY events DESC;

-- API usage events with token and cost fields
SELECT Timestamp,
       LogAttributes['user.email'] AS user_email,
       LogAttributes['session.id'] AS session_id,
       LogAttributes['prompt.id'] AS prompt_id,
       LogAttributes['model'] AS model,
       toFloat64OrZero(LogAttributes['cost_usd']) AS cost_usd,
       toUInt64OrZero(LogAttributes['input_tokens']) AS input_tokens,
       toUInt64OrZero(LogAttributes['output_tokens']) AS output_tokens,
       toUInt64OrZero(LogAttributes['cache_read_tokens']) AS cache_read_tokens,
       toUInt64OrZero(LogAttributes['cache_creation_tokens']) AS cache_creation_tokens,
       LogAttributes['request_id'] AS request_id
FROM otel_logs
WHERE ServiceName = 'claude-code'
  AND LogAttributes['event.name'] = 'api_request'
ORDER BY Timestamp DESC
LIMIT 100;

-- Tool calls, including detailed parameters/input when OTEL_LOG_TOOL_DETAILS=1
SELECT Timestamp,
       LogAttributes['tool_name'] AS tool_name,
       LogAttributes['tool_use_id'] AS tool_use_id,
       LogAttributes['success'] AS success,
       LogAttributes['duration_ms'] AS duration_ms,
       LogAttributes['tool_parameters'] AS tool_parameters,
       LogAttributes['tool_input'] AS tool_input
FROM otel_logs
WHERE ServiceName = 'claude-code'
  AND LogAttributes['event.name'] = 'tool_result'
ORDER BY Timestamp DESC
LIMIT 100;

-- Files touched from event tool_input/tool_parameters
WITH
  LogAttributes['tool_input'] AS ti,
  LogAttributes['tool_parameters'] AS tp,
  multiIf(
    JSONExtractString(ti, 'file_path') != '', JSONExtractString(ti, 'file_path'),
    JSONExtractString(ti, 'path') != '', JSONExtractString(ti, 'path'),
    JSONExtractString(ti, 'notebook_path') != '', JSONExtractString(ti, 'notebook_path'),
    JSONExtractString(tp, 'file_path') != '', JSONExtractString(tp, 'file_path'),
    ''
  ) AS file_path
SELECT Timestamp,
       LogAttributes['tool_name'] AS tool_name,
       LogAttributes['tool_use_id'] AS tool_use_id,
       file_path,
       ti AS tool_input,
       tp AS tool_parameters
FROM otel_logs
WHERE ServiceName = 'claude-code'
  AND LogAttributes['event.name'] IN ('tool_result', 'tool_decision')
  AND file_path != ''
ORDER BY Timestamp DESC
LIMIT 100;

-- Trace span hierarchy
SELECT Timestamp,
       TraceId,
       SpanId,
       ParentSpanId,
       SpanName,
       Duration / 1000000 AS duration_ms,
       StatusCode,
       toString(SpanAttributes) AS span_attributes
FROM otel_traces
WHERE ServiceName = 'claude-code'
ORDER BY Timestamp DESC
LIMIT 100;

-- Complete raw API bodies ingested from OTEL_LOG_RAW_API_BODIES=file:<dir>
SELECT IngestedAt,
       DedupKey,
       Kind,
       RequestOrBodyId,
       Model,
       RequestId,
       StopReason,
       BodyBytes,
       BodySHA256,
       substring(Body, 1, 4000) AS body_preview
FROM claude_raw_api_bodies_deduped
ORDER BY IngestedAt DESC
LIMIT 100;
