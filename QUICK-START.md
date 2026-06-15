# Quick Start

This guide gets the local Claude Code OpenTelemetry stack running after cloning the repository.

## Requirements

Install these before starting:

- Docker Desktop or Docker Engine with Docker Compose v2
- `make`
- `bash`
- `curl`
- Claude Code installed and authenticated

Optional but useful:

- `jq` for inspecting Prometheus/ClickHouse API responses
- VS Code, Cursor, or another editor if you launch Claude Code from an integrated terminal

## 1. Clone the Repository

```bash
git clone <this-repository>
cd claude-code-otel-full-local
```

## 2. Optional: Customize Local Settings

The stack works without a `.env` file. To customize Grafana login settings:

```bash
cp .env.EXAMPLE .env
```

Then edit `.env` as needed.

Default Grafana login:

```text
admin / local-admin
```

## 3. Start the Stack

```bash
make start
```

This creates and starts the local containers, volumes, and network. It also runs the one-shot init containers that prepare Tempo and OpenTelemetry Collector volume permissions.

## 4. Verify the Stack

```bash
make smoke
```

Equivalent command:

```bash
make smoke-test
```

Print local endpoints:

```bash
make endpoints
```

Equivalent command:

```bash
make print-endpoints
```

Open Grafana:

```text
http://127.0.0.1:3000
```

## 5. Enable Claude Code Telemetry in a Terminal

The Docker stack can run in one terminal, but Claude Code needs telemetry environment variables in the terminal where `claude` runs.

For a one-off shell, from the root of this cloned project:

```bash
source ./scripts/source-claude-otel-everything.env
cd /path/to/your/project
claude
```

The env script resolves the stack root from the script location, not from your current directory. That means this also works from another project directory:

```bash
cd ~/some-project
source /absolute/path/to/claude-code-otel-full-local/scripts/source-claude-otel-everything.env
claude
```

## 6. Add a Shell Alias

Add this to your `~/.bashrc`:

```bash
alias claude-otel='source "$HOME/path/to/claude-code-otel-full-local/scripts/source-claude-otel-everything.env"'
```

Replace `path/to/claude-code-otel-full-local` with the actual path to this repository.

On macOS, if your terminal starts Bash as a login shell and does not read `~/.bashrc`, either add the alias to `~/.bash_profile` or make `~/.bash_profile` source `~/.bashrc`:

```bash
if [ -f "$HOME/.bashrc" ]; then
  source "$HOME/.bashrc"
fi
```

For zsh or another shell, use the equivalent startup file, such as `~/.zshrc`.

## 7. Use the Alias in Every New Terminal

Environment variables are scoped to the shell session where they are exported. Run this in every new terminal that should launch Claude Code with telemetry enabled:

```bash
claude-otel
```

Then start Claude Code or an editor from that same terminal, for example:

```bash
claude
```

```bash
code .
```

```bash
cursor .
```

If you open a separate terminal later, run `claude-otel` again before starting `claude`, `code .`, or `cursor .`.

## 8. Wait for Dashboards to Populate

After a Claude Code prompt finishes, Prometheus-backed panels can take 10–30 seconds to populate because metrics are exported, scraped, and then queried on intervals. ClickHouse event panels may populate sooner.

## 9. Stop Containers Without Deleting Data

```bash
make stop
```

Start them again:

```bash
make start
```

## 10. Destroy the Stack and Stored Telemetry

This removes containers, the Compose network, named volumes, orphans, and locally built images. It deletes stored telemetry data in Docker volumes.

```bash
make destroy
```

Destroy and remove all images used by the Compose file, including pulled images:

```bash
make destroy DESTROY_RMI=all
```

Destroy containers, networks, volumes, and orphans but keep images (i.e., less destructive than `make destroy`):

```bash
make destroy DESTROY_RMI=
```

`make destroy` does not delete host bind-mounted files under `./claude-raw-api-bodies`, though the raw-body loader deletes ingested JSON files by default.
