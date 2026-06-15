# Claude Code OTel Local

A turnkey local observability stack for Claude Code using OpenTelemetry, Docker Compose, Grafana, Prometheus, ClickHouse, Loki, and Tempo.

This project is designed for local development and analysis. It captures Claude Code metrics, logs/events, traces, and optional raw API body files, then exposes them through Grafana dashboards and queryable backends.

## Quick Start

Read [QUICK-START.md](./QUICK-START.md) for the minimal setup path.

The short version:

```bash
make start
make smoke
source ./scripts/source-claude-otel-everything.env
cd /path/to/your/project
claude
```

Open Grafana:

```text
http://127.0.0.1:3000
```

Default Login:

```text
admin / local-admin
```

## What this Stack Provides

| Component | Purpose |
| --- | --- |
| OpenTelemetry Collector | Receives Claude Code OTLP metrics, logs/events, and traces. |
| Prometheus | Stores metric time series for fast dashboard cards and charts. |
| ClickHouse | Stores detailed logs/events, traces, metrics, and deduplicated raw API body records for BI-style analysis. |
| Loki | Stores and explores log/event streams. |
| Tempo | Stores and explores distributed traces. |
| Grafana | Provides dashboards and Explore views over Prometheus, ClickHouse, Loki, and Tempo. |
| raw-body-loader | Copies untruncated Claude Code raw API body JSON files into ClickHouse and deletes the temporary source files after verified ingestion. |

## Claude Code Telemetry Coverage

Claude Code exports telemetry through OpenTelemetry. The official monitoring docs describe metrics as time series data, events through the logs/events protocol, and optional distributed traces through the traces protocol.

Relevant docs:

- <https://code.claude.com/docs/en/monitoring-usage>

This stack enables and routes:

```text
Claude Code metrics       -> OTel Collector -> Prometheus + ClickHouse
Claude Code logs/events   -> OTel Collector -> Loki + ClickHouse
Claude Code traces        -> OTel Collector -> Tempo + ClickHouse
Raw API body JSON files   -> raw-body-loader -> ClickHouse
```

## Repository Layout

```text
.
├── .env.EXAMPLE                 # Optional local configuration template for Grafana credentials/theme and other Compose overrides.
├── .gitignore                   # Keeps local runtime data, secrets, cache files, and OS/editor artifacts out of Git.
├── .vscode/                     # Optional VS Code workspace helpers, including YAML schema mapping for Collector config.
├── LICENSE                      # MIT license for this repository's source, docs, scripts, configs, and dashboards.
├── Makefile                     # Convenience targets for starting, stopping, destroying, smoke testing, and printing endpoints.
├── QUICK-START.md               # Minimal clone-to-running guide for users who want the fastest setup path.
├── README.md                    # Main project documentation, architecture, configuration, and troubleshooting guide.
├── claude-raw-api-bodies/       # Local host spool directory where Claude Code writes raw request/response JSON files.
├── clickhouse/
│   └── initdb/                  # ClickHouse bootstrap SQL for raw-body tables, deduped views, and startup initialization.
├── docker-compose.yml           # Complete local observability stack definition and service wiring.
├── grafana/                     # Grafana provisioning, datasources, and dashboards for Claude Code telemetry.
├── loki-config.yaml             # Loki configuration for local log/event storage.
├── otel-collector-config.yaml   # OpenTelemetry Collector pipelines for metrics, logs/events, traces, and raw-body file logs.
├── prometheus.yml               # Prometheus scrape configuration for Collector-exported Claude Code metrics.
├── raw-body-loader/             # Python sidecar that ingests raw API body JSON files into ClickHouse and safely deletes them.
├── scripts/                     # Shell helpers for endpoint output, smoke testing, and sourcing Claude Code telemetry env vars.
├── sql/                         # ClickHouse and Prometheus query examples for debugging, validation, and dashboard development.
└── tempo.yaml                   # Tempo configuration for local trace storage.
```

## Requirements

- Docker Desktop or Docker Engine with Docker Compose v2
- `make`
- `bash`
- `curl`
- Claude Code installed and authenticated

Optional:

- `jq` for API inspection commands
- VS Code or Cursor if you launch Claude Code from an integrated terminal

## Make Targets

| Target | Purpose |
| --- | --- |
| `make start` | Create/start the stack and remove completed init containers. |
| `make stop` | Stop containers without deleting containers, volumes, images, or telemetry data. |
| `make endpoints` | Print local endpoint URLs and Grafana login information. |
| `make print-endpoints` | Alias for `make endpoints`. |
| `make smoke` | Check Collector, Prometheus, Loki, Tempo, and ClickHouse readiness. |
| `make smoke-test` | Alias for `make smoke`. |
| `make destroy` | Remove containers, network, named volumes, orphans, and locally built images. Deletes telemetry data in Docker volumes. |
| `make destroy DESTROY_RMI=all` | Also remove pulled images used by the Compose file. |
| `make destroy DESTROY_RMI=` | Remove containers, network, named volumes, and orphans while keeping images. |

## Configuration

The stack runs with safe local defaults. Optional Docker Compose overrides can be placed in `.env`:

```bash
cp .env.EXAMPLE .env
```

Current `.env.EXAMPLE` values:

```text
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=local-admin
GRAFANA_AUTH_ANONYMOUS_ENABLED=false
GRAFANA_DEFAULT_THEME=light
```

Ports are bound to `127.0.0.1` in `docker-compose.yml`. Do not expose this stack on `0.0.0.0` without adding real authentication, TLS, retention controls, and redaction.

## Telemetry Profiles

### Full-detail Profile

Use this when you want maximum local fidelity:

```bash
source ./scripts/source-claude-otel-everything.env
claude
```

This enables:

```text
CLAUDE_CODE_ENABLE_TELEMETRY=1
OTEL_METRICS_EXPORTER=otlp
OTEL_LOGS_EXPORTER=otlp
OTEL_TRACES_EXPORTER=otlp
CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1
OTEL_LOG_USER_PROMPTS=1
OTEL_LOG_TOOL_DETAILS=1
OTEL_LOG_TOOL_CONTENT=1
OTEL_LOG_RAW_API_BODIES=file:<stack-root>/claude-raw-api-bodies
```

The script resolves the stack root from the script location. You can source it from any working directory and Claude Code will still write raw API body files under this repository's `claude-raw-api-bodies` directory.

### Redacted Profile

Use this when you want all OTel signal types without prompt content, tool content, or raw API body files:

```bash
source ./scripts/source-claude-otel-redacted-all-signals.env
claude
```

### Container Profile

Use this when Claude Code itself runs inside another Docker container and needs to reach this stack through Docker Desktop's host gateway:

```bash
source ./scripts/source-claude-otel-everything-container.env
claude
```

## Raw API Body Handling

When the full-detail profile is used, Claude Code writes raw API request/response JSON files to:

```text
./claude-raw-api-bodies
```

The `raw-body-loader` container treats that directory as a temporary spool:

1. Waits for files to be stable for `INGEST_MIN_AGE_SECONDS`.
2. Inserts complete file bodies into `otel.claude_raw_api_bodies`.
3. Verifies each row exists in ClickHouse using `DedupKey`.
4. Exposes deduplicated rows through `otel.claude_raw_api_bodies_deduped`.
5. Deletes source JSON files after successful, verified ingestion and `DELETE_AFTER_INGEST_MIN_AGE_SECONDS`.
6. Prunes its state cache so `state.json` does not grow without bound.

Default raw-body loader settings:

```text
DELETE_AFTER_INGEST=1
INGEST_MIN_AGE_SECONDS=10
DELETE_AFTER_INGEST_MIN_AGE_SECONDS=60
```

The raw body directory is a landing zone, not the durable store. ClickHouse is the durable searchable copy.

## Dashboards

Grafana provisions three dashboards:

```text
Claude Code / 00 Full OTel Overview
Claude Code / 01 Events BI Explorer
Claude Code / 02 Tools Files Traces Raw Bodies
```

The overview dashboard uses Prometheus for metric cards and metric time-series panels. ClickHouse dashboards provide detailed event, trace, tool, file, and raw-body inspection.

Prometheus-backed panels may take 10–30 seconds to populate after a prompt because Claude Code exports metrics on an interval, Prometheus scrapes on an interval, and Grafana refreshes on an interval.

Some panels remain empty until the relevant activity occurs. For example, line-change metrics require Claude Code to edit files, and pull request metrics require pull request activity.

## Data Locations

Prometheus metrics include Claude Code counters such as:

```text
claude_code_session_count_total
claude_code_token_usage_tokens_total
claude_code_cost_usage_USD_total
claude_code_active_time_seconds_total
claude_code_lines_of_code_count_total
claude_code_commit_count_total
claude_code_pull_request_count_total
claude_code_code_edit_tool_decision_total
```

ClickHouse tables/views include:

```text
otel.otel_logs
otel.otel_traces
otel.otel_metrics_sum
otel.otel_metrics_gauge
otel.otel_metrics_histogram
otel.otel_metrics_exp_histogram
otel.otel_metrics_summary
otel.claude_raw_api_bodies
otel.claude_raw_api_bodies_deduped
```

Useful query examples are in:

```text
sql/prometheus-cookbook.promql
sql/claude-code-clickhouse-cookbook.sql
```

## Security and Privacy

This stack is intentionally high-fidelity. Depending on the profile, stored telemetry may include:

```text
prompt text
tool inputs and outputs
Bash commands
file paths
source snippets
raw Anthropic Messages API request/response JSON
user and account identifiers
cost and token metadata
```

Keep this stack local unless you have intentionally designed a secure deployment model.

## Troubleshooting

### Grafana still asks for the default admin password reset

Grafana only reads `GF_SECURITY_ADMIN_PASSWORD` on first database creation. If you already created the `grafana_data` volume, recreate that volume or run `make destroy` and `make start` for a clean local reset.

### Loki returns 503 on the first readiness check

The smoke test retries Loki readiness. A short delay during startup is normal.

### Prometheus cards show zero immediately after a prompt

Wait 10–30 seconds and refresh. Prometheus-backed cards depend on Claude Code export timing, Collector exposure, Prometheus scraping, and Grafana refresh timing.

### Raw body files are not appearing in ClickHouse

Check that you sourced the env script from the repository, or by absolute path, before starting Claude Code:

```bash
source /absolute/path/to/claude-code-otel-full-local/scripts/source-claude-otel-everything.env
claude
```

Then inspect:

```bash
docker compose logs raw-body-loader
```

## References

- Claude Code monitoring: <https://code.claude.com/docs/en/monitoring-usage>
- Docker Compose: <https://docs.docker.com/compose/>
- Grafana Docker configuration: <https://grafana.com/docs/grafana/latest/setup-grafana/configure-docker/>

## License

This repository is licensed under the MIT License. See [LICENSE](./LICENSE).

Third-party container images, Grafana plugins, and external tools referenced by this project are licensed by their respective projects and maintainers.
