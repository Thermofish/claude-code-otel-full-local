#!/usr/bin/env python3
"""Ingest Claude Code raw API body JSON files into ClickHouse.

Claude Code can write untruncated Anthropic Messages API request/response JSON
files when `OTEL_LOG_RAW_API_BODIES=file:<dir>` is enabled. Those files are
excellent forensic records, but they are not directly queryable by Grafana or
SQL tooling.

This sidecar treats `RAW_BODY_DIR` as a temporary spool directory:

1. Wait until each `*.json` file is stable for `INGEST_MIN_AGE_SECONDS`.
2. Read the file and calculate a deterministic `DedupKey`.
3. Insert the full body into `CLICKHOUSE_DATABASE.CLICKHOUSE_TABLE`.
4. Verify the row is readable from ClickHouse.
5. Record temporary loader state for files still present in the spool.
6. Optionally delete source files after successful, verified ingestion.
7. Prune state for source files that no longer exist.

The durable copy is ClickHouse. The local state file is only a working cache for
currently present spool files, not a permanent history table. Duplicate logical
records are prevented by the `DedupKey` identity:

    SHA256(Kind + NUL + FileName + NUL + BodySHA256)

The loader uses only Python's standard library so the container does not need a
custom image or pip-installed dependencies.
"""

from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, TextIO

try:
    import fcntl
except ImportError:  # pragma: no cover - the shipped container is Linux.
    fcntl = None  # type: ignore[assignment]

RAW_BODY_DIR = Path(os.environ.get("RAW_BODY_DIR", "/raw-api-bodies"))
STATE_PATH = Path(os.environ.get("RAW_BODY_LOADER_STATE", "/state/state.json"))
CLICKHOUSE_URL = os.environ.get("CLICKHOUSE_URL", "http://clickhouse:8123").rstrip("/")
DATABASE = os.environ.get("CLICKHOUSE_DATABASE", "otel")
TABLE = os.environ.get("CLICKHOUSE_TABLE", "claude_raw_api_bodies")
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "2"))
LOG_EVERY_SCAN = os.environ.get("LOG_EVERY_SCAN", "0") == "1"
DELETE_AFTER_INGEST = os.environ.get("DELETE_AFTER_INGEST", "1").strip().lower() in {"1", "true", "yes", "on"}
DELETE_AFTER_INGEST_MIN_AGE_SECONDS = float(os.environ.get("DELETE_AFTER_INGEST_MIN_AGE_SECONDS", "60"))
INGEST_MIN_AGE_SECONDS = float(os.environ.get("INGEST_MIN_AGE_SECONDS", "10"))
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

State = Dict[str, Dict[str, str]]


def _validate_ident(value: str, name: str) -> str:
    """Return a ClickHouse identifier after validating its safe shape."""

    if not IDENT_RE.match(value):
        raise ValueError(f"Invalid {name}: {value!r}")
    return value


def _validate_dedup_key(value: str) -> str:
    """Return a DedupKey after validating it is a lowercase SHA-256 hex digest."""

    if not HEX64_RE.match(value):
        raise ValueError(f"Invalid DedupKey: {value!r}")
    return value


def clickhouse(query: str, data: bytes | None = None) -> bytes:
    """Execute a ClickHouse HTTP query using POST for all operations.

    DDL and SELECT queries are sent in the POST body. Inserts keep the query in
    the URL and send JSONEachRow data in the request body. POST is used for DDL
    because ClickHouse can reject mutating statements sent as GET requests.
    """

    if data is None:
        url = f"{CLICKHOUSE_URL}/"
        payload = query.encode("utf-8")
    else:
        url = f"{CLICKHOUSE_URL}/?query={urllib.parse.quote(query)}"
        payload = data

    req = urllib.request.Request(url, data=payload, method="POST")
    if data is not None:
        req.add_header("Content-Type", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ClickHouse HTTP {exc.code}: {detail}") from exc


def clickhouse_text(query: str) -> str:
    """Execute a ClickHouse query and return stripped UTF-8 text."""

    return clickhouse(query).decode("utf-8", errors="replace").strip()


def ensure_table() -> None:
    """Create and validate the raw-body table and deduped view.

    This is greenfield schema enforcement. If a table with the target name exists
    without `DedupKey`, startup fails so the operator can recreate the table or
    reset the ClickHouse volume instead of silently running a non-idempotent
    schema.
    """

    db = _validate_ident(DATABASE, "database")
    table = _validate_ident(TABLE, "table")
    view = _validate_ident(f"{table}_deduped", "deduped view")

    clickhouse(f"CREATE DATABASE IF NOT EXISTS {db}")
    clickhouse(f"""
CREATE TABLE IF NOT EXISTS {db}.{table}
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
ORDER BY DedupKey
""")

    has_dedup_key = clickhouse_text(f"""
SELECT count()
FROM system.columns
WHERE database = '{db}'
  AND table = '{table}'
  AND name = 'DedupKey'
""")
    if has_dedup_key != "1":
        raise RuntimeError(
            f"{db}.{table} exists but does not contain DedupKey. "
            "This greenfield hardening requires the dedup schema; "
            "drop the old table or recreate ClickHouse volumes."
        )

    clickhouse(f"CREATE OR REPLACE VIEW {db}.{view} AS SELECT * FROM {db}.{table} FINAL")


def load_state() -> State:
    """Load the spool-state cache from disk.

    Invalid or corrupt state is ignored rather than blocking ingestion. ClickHouse
    remains the source of truth for deduplication, so losing this cache should not
    create duplicate logical records.
    """

    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as exc:
        print(f"warning: failed to read state {STATE_PATH}: {exc}", file=sys.stderr)
        return {}

    state: State = {}
    if not isinstance(raw, dict):
        return state

    for key, value in raw.items():
        if not isinstance(value, dict):
            continue
        record = {str(k): str(v) for k, v in value.items() if isinstance(k, str)}
        if "sha" in record and "dedup_key" in record:
            state[str(key)] = record
    return state


def save_state(state: State) -> None:
    """Persist the state cache with an atomic replace and best-effort fsync."""

    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(STATE_PATH)
    try:
        dir_fd = os.open(str(STATE_PATH.parent), os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except Exception:
        # Some filesystems do not support directory fsync. The atomic replace is
        # still the primary correctness boundary.
        pass


def acquire_process_lock() -> TextIO:
    """Acquire an exclusive loader lock in the state volume.

    The stack runs one loader container, but the lock protects against accidental
    second processes sharing the same `/state` volume.
    """

    if fcntl is None:
        raise RuntimeError("fcntl is required for the raw-body-loader process lock")

    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_path = STATE_PATH.with_suffix(".lock")
    lock_file = lock_path.open("w", encoding="utf-8")
    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
    print(f"raw-body-loader acquired process lock: {lock_path}", flush=True)
    return lock_file


def infer_kind(path: Path) -> str:
    """Infer request/response/unknown from Claude Code's raw-body filename."""

    name = path.name
    if name.endswith(".request.json"):
        return "request"
    if name.endswith(".response.json"):
        return "response"
    return "unknown"


def infer_id(path: Path) -> str:
    """Return the filename stem without Claude Code's request/response suffix."""

    name = path.name
    for suffix in (".request.json", ".response.json"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def iso_from_mtime_ns(mtime_ns: int) -> str:
    """Convert nanosecond file mtime to ClickHouse DateTime64(3) text."""

    return dt.datetime.fromtimestamp(mtime_ns / 1_000_000_000, tz=dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def compute_dedup_key(kind: str, file_name: str, body_sha256: str) -> str:
    """Compute the logical identity for a raw body record."""

    material = f"{kind}\0{file_name}\0{body_sha256}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def make_row(path: Path) -> Dict[str, Any] | None:
    """Build a ClickHouse row for a stable source file.

    Returns `None` when the file is too new or changes while being read. The next
    scan will retry it.
    """

    before = path.stat()
    if time.time() - before.st_mtime < INGEST_MIN_AGE_SECONDS:
        return None

    raw = path.read_bytes()
    after = path.stat()
    if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
        return None

    body = raw.decode("utf-8", errors="replace")
    body_sha = hashlib.sha256(raw).hexdigest()
    kind = infer_kind(path)
    dedup_key = compute_dedup_key(kind, path.name, body_sha)
    parsed_ok = 0
    model = request_id = stop_reason = query_source = ""

    try:
        obj = json.loads(body)
        parsed_ok = 1
        if isinstance(obj, dict):
            model = str(obj.get("model") or "")
            request_id = str(obj.get("request_id") or obj.get("id") or "")
            stop_reason = str(obj.get("stop_reason") or "")
            query_source = str(obj.get("query_source") or "")
    except Exception:
        pass

    return {
        "DedupKey": dedup_key,
        "ModifiedAt": iso_from_mtime_ns(after.st_mtime_ns),
        "FileName": path.name,
        "FilePath": str(path),
        "Kind": kind,
        "RequestOrBodyId": infer_id(path),
        "Body": body,
        "BodyBytes": len(raw),
        "BodySHA256": body_sha,
        "ParsedOk": parsed_ok,
        "Model": model,
        "RequestId": request_id,
        "StopReason": stop_reason,
        "QuerySource": query_source,
    }


def record_exists(dedup_key: str) -> bool:
    """Return True when ClickHouse already has a row for `DedupKey`."""

    db = _validate_ident(DATABASE, "database")
    table = _validate_ident(TABLE, "table")
    key = _validate_dedup_key(dedup_key)
    result = clickhouse_text(f"SELECT count() FROM {db}.{table} WHERE DedupKey = '{key}'")
    return int(result or "0") > 0


def insert_row(row: Dict[str, Any]) -> None:
    """Insert one raw body row into ClickHouse."""

    db = _validate_ident(DATABASE, "database")
    table = _validate_ident(TABLE, "table")
    payload = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
    clickhouse(f"INSERT INTO {db}.{table} FORMAT JSONEachRow", payload)


def state_matches(state: State, path: Path, row: Dict[str, Any]) -> bool:
    """Return True when local state matches the current file row identity."""

    record = state.get(str(path)) or {}
    return record.get("sha") == row["BodySHA256"] and record.get("dedup_key") == row["DedupKey"]


def mark_state(state: State, path: Path, row: Dict[str, Any]) -> None:
    """Record that a current source file has been verified in ClickHouse."""

    state[str(path)] = {
        "sha": str(row["BodySHA256"]),
        "dedup_key": str(row["DedupKey"]),
        "kind": str(row["Kind"]),
        "file_name": str(row["FileName"]),
        "last_confirmed_at": dt.datetime.now(tz=dt.timezone.utc).isoformat(),
    }
    save_state(state)


def forget_state(state: State, path: Path) -> None:
    """Remove a source file from state after safe deletion or pruning."""

    if state.pop(str(path), None) is None:
        return
    try:
        save_state(state)
    except Exception as exc:
        # A stale state entry is harmless. It will be pruned on a later successful
        # scan because ClickHouse is the durable source of truth.
        print(f"warning: failed to prune state for {path}: {exc}", file=sys.stderr)


def prune_state_for_missing_paths(state: State, paths: list[Path]) -> int:
    """Drop state entries for files that are no longer present in the spool."""

    current = {str(path) for path in paths}
    stale = [key for key in list(state) if key not in current]
    if not stale:
        return 0
    for key in stale:
        state.pop(key, None)
    save_state(state)
    return len(stale)


def current_file_sha256_if_stable(path: Path) -> str | None:
    """Return the current SHA-256 only if the file is stable during the read."""

    try:
        before = path.stat()
        raw = path.read_bytes()
        after = path.stat()
    except FileNotFoundError:
        return None

    if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
        return None

    return hashlib.sha256(raw).hexdigest()


def delete_ingested_file(path: Path, dedup_key: str, expected_body_sha256: str) -> bool:
    """Delete a source file only after proving the durable ClickHouse row exists."""

    if not DELETE_AFTER_INGEST:
        return False
    try:
        age_seconds = time.time() - path.stat().st_mtime
        if age_seconds < DELETE_AFTER_INGEST_MIN_AGE_SECONDS:
            return False

        current_sha = current_file_sha256_if_stable(path)
        if current_sha is None:
            return False
        if current_sha != expected_body_sha256:
            print(
                f"warning: not deleting {path}: current file content changed after ClickHouse ingest",
                file=sys.stderr,
            )
            return False

        if not record_exists(dedup_key):
            return False

        path.unlink(missing_ok=True)
        print(f"deleted ingested raw body file: {path}", flush=True)
        return True
    except FileNotFoundError:
        return False
    except Exception as exc:
        print(f"warning: failed to delete ingested raw body file {path}: {exc}", file=sys.stderr)
        return False


def delete_and_forget_if_ready(state: State, path: Path, dedup_key: str, expected_body_sha256: str) -> int:
    """Delete a verified source file and prune its state entry when eligible."""

    if delete_ingested_file(path, dedup_key, expected_body_sha256):
        forget_state(state, path)
        return 1
    return 0


def handle_path(path: Path, state: State) -> tuple[int, int, int]:
    """Process one raw body file.

    Returns a tuple of `(ingested, deleted, skipped)` counters.
    """

    row = make_row(path)
    if row is None:
        return 0, 0, 1

    dedup_key = str(row["DedupKey"])
    body_sha = str(row["BodySHA256"])

    if state_matches(state, path, row):
        if not record_exists(dedup_key):
            # State survived but ClickHouse was wiped. Reinsert instead of deleting.
            insert_row(row)
            if not record_exists(dedup_key):
                raise RuntimeError(f"ClickHouse insert verification failed for {path}")
            mark_state(state, path, row)
            deleted = delete_and_forget_if_ready(state, path, dedup_key, body_sha)
            return 1, deleted, 0
        deleted = delete_and_forget_if_ready(state, path, dedup_key, body_sha)
        return 0, deleted, 0

    if record_exists(dedup_key):
        # Idempotency path: the row exists even if local state is missing/corrupt.
        mark_state(state, path, row)
        deleted = delete_and_forget_if_ready(state, path, dedup_key, body_sha)
        return 0, deleted, 0

    insert_row(row)
    if not record_exists(dedup_key):
        raise RuntimeError(f"ClickHouse insert verification failed for {path}")
    mark_state(state, path, row)
    deleted = delete_and_forget_if_ready(state, path, dedup_key, body_sha)
    return 1, deleted, 0


def scan_once(state: State) -> tuple[int, int, int, int]:
    """Scan the spool once and return `(ingested, deleted, skipped, pruned)`."""

    pattern = str(RAW_BODY_DIR / "**" / "*.json")
    paths = sorted(Path(p) for p in glob.glob(pattern, recursive=True) if Path(p).is_file())
    pruned = prune_state_for_missing_paths(state, paths)
    ingested = deleted = skipped = 0
    for path in paths:
        try:
            did_ingest, did_delete, did_skip = handle_path(path, state)
            ingested += did_ingest
            deleted += did_delete
            skipped += did_skip
        except Exception as exc:
            print(f"warning: failed to process {path}: {exc}", file=sys.stderr)
    return ingested, deleted, skipped, pruned


def main() -> int:
    """Run the loader forever."""

    RAW_BODY_DIR.mkdir(parents=True, exist_ok=True)
    lock_file = acquire_process_lock()
    # Keep a reference open for the lifetime of the process so the flock is held.
    _ = lock_file

    print(
        f"raw-body-loader watching {RAW_BODY_DIR}; writing to {DATABASE}.{TABLE} at {CLICKHOUSE_URL}; "
        f"delete_after_ingest={DELETE_AFTER_INGEST}; "
        f"delete_min_age_seconds={DELETE_AFTER_INGEST_MIN_AGE_SECONDS}; "
        f"ingest_min_age_seconds={INGEST_MIN_AGE_SECONDS}",
        flush=True,
    )

    while True:
        try:
            ensure_table()
            break
        except Exception as exc:
            print(f"waiting for ClickHouse: {exc}", file=sys.stderr)
            time.sleep(2)

    state = load_state()
    while True:
        try:
            ingested, deleted, skipped, pruned = scan_once(state)
            if ingested or deleted or skipped or pruned or LOG_EVERY_SCAN:
                print(
                    f"ingested {ingested} raw body file(s); "
                    f"deleted {deleted} source file(s); "
                    f"skipped {skipped} not-yet-stable file(s); "
                    f"pruned {pruned} stale state entry/entries",
                    flush=True,
                )
        except Exception as exc:
            print(f"error during scan: {exc}", file=sys.stderr)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
