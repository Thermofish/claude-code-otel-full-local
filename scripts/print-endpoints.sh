#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd -P)"
STACK_ROOT="$(cd "$SCRIPT_DIR/.." >/dev/null 2>&1 && pwd -P)"
RAW_BODY_DIR="${CLAUDE_OTEL_RAW_API_BODIES_DIR:-$STACK_ROOT/claude-raw-api-bodies}"

read_dotenv_value() {
  local key="$1"
  local default_value="$2"
  local dotenv="$STACK_ROOT/.env"
  local value=""

  if [[ -f "$dotenv" ]]; then
    value="$(awk -F= -v key="$key" '
      $0 !~ /^[[:space:]]*#/ && $1 == key {
        sub(/^[^=]*=/, "")
        gsub(/^[[:space:]]+|[[:space:]]+$/, "")
        gsub(/^\"|\"$/, "")
        gsub(/^\047|\047$/, "")
        print
        exit
      }
    ' "$dotenv")"
  fi

  printf '%s' "${value:-$default_value}"
}

GRAFANA_ADMIN_USER="${GRAFANA_ADMIN_USER:-$(read_dotenv_value GRAFANA_ADMIN_USER admin)}"
GRAFANA_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-$(read_dotenv_value GRAFANA_ADMIN_PASSWORD local-admin)}"

cat <<EOF
Local endpoints:
  Grafana:                 http://127.0.0.1:3000       ${GRAFANA_ADMIN_USER} / ${GRAFANA_ADMIN_PASSWORD}
  OTel Collector gRPC:     http://127.0.0.1:4317
  OTel Collector HTTP:     http://127.0.0.1:4318
  OTel Collector health:   http://127.0.0.1:13133
  OTel Collector metrics:  http://127.0.0.1:8888/metrics
  Prometheus:              http://127.0.0.1:9090
  Loki:                    http://127.0.0.1:3100
  Tempo:                   http://127.0.0.1:3200
  ClickHouse HTTP:         http://127.0.0.1:8123
  ClickHouse native:       127.0.0.1:9000
  Raw API body dir:        $RAW_BODY_DIR
EOF
