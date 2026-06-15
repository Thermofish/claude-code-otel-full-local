#!/usr/bin/env bash
set -euo pipefail

check() {
  local name="$1"
  local url="$2"
  local attempts="${3:-30}"
  local sleep_seconds="${4:-2}"

  echo -n "${name}: "

  for attempt in $(seq 1 "$attempts"); do
    body="$(curl -fsS "$url" 2>&1)" && {
      echo "ok"
      return 0
    }

    if [[ "$attempt" -eq "$attempts" ]]; then
      echo "failed"
      echo "  url: $url"
      echo "  last response/error:"
      echo "$body" | sed 's/^/    /'
      return 1
    fi

    sleep "$sleep_seconds"
  done
}

echo "Checking local stack endpoints..."
check "collector health" "http://127.0.0.1:13133/"
check "prometheus" "http://127.0.0.1:9090/-/healthy"
check "loki" "http://127.0.0.1:3100/ready" 20 1
check "tempo" "http://127.0.0.1:3200/ready"
check "clickhouse" "http://127.0.0.1:8123/?query=SELECT%201"

echo
cat <<'EOF'
After running at least one Claude Code prompt with:
  source ./scripts/source-claude-otel-everything.env
  claude

Open:
  http://127.0.0.1:3000/dashboards

Useful Prometheus checks:
  {__name__=~"claude_code_.*"}
  sum((clamp_min(max_over_time(claude_code_token_usage_tokens_total[1h]) - max_over_time(claude_code_token_usage_tokens_total[1h] offset 1h), 0)) or max_over_time(claude_code_token_usage_tokens_total[1h]))
  sum((clamp_min(max_over_time(claude_code_cost_usage_USD_total[1h]) - max_over_time(claude_code_cost_usage_USD_total[1h] offset 1h), 0)) or max_over_time(claude_code_cost_usage_USD_total[1h]))
  count(count by (session_id) (max_over_time(claude_code_session_count_total[24h])))

Useful ClickHouse checks:
  SELECT count() FROM otel.otel_logs WHERE ServiceName='claude-code';
  SELECT count() FROM otel.otel_traces WHERE ServiceName='claude-code';
  SELECT count() FROM otel.claude_raw_api_bodies_deduped;
EOF
