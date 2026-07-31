"""Command line entry point for rpclat."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .probe import (
    DEFAULT_METHOD,
    ProbeError,
    block_lag,
    load_endpoints,
    open_store,
    probe_endpoint,
    store_samples,
    summarize,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rpclat",
        description="Measure JSON-RPC latency and block freshness per endpoint.",
    )
    parser.add_argument("endpoints", type=Path, help="file with one endpoint per line")
    parser.add_argument("--samples", type=int, default=5, help="requests per endpoint")
    parser.add_argument("--timeout", type=float, default=5.0, help="seconds per request")
    parser.add_argument("--method", default=DEFAULT_METHOD, help="RPC method to call")
    parser.add_argument("--db", type=Path, help="SQLite file for sample history")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON")
    return parser


def _cell(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def render_table(report: dict[str, dict[str, object]]) -> str:
    columns = ("endpoint", "n", "min_ms", "median_ms", "p95_ms", "block", "lag")
    keys = ("count", "min_ms", "median_ms", "p95_ms", "block", "lag")
    rows = []
    for name, info in report.items():
        rows.append([name, *(_cell(info[key]) for key in keys)])
    widths = [
        max(len(columns[i]), *(len(row[i]) for row in rows))
        for i in range(len(columns))
    ]
    lines = ["  ".join(columns[i].ljust(widths[i]) for i in range(len(columns))).rstrip()]
    for row in rows:
        lines.append(
            "  ".join(row[i].ljust(widths[i]) for i in range(len(columns))).rstrip()
        )
    return "\n".join(lines)


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.samples < 1:
        print("rpclat: --samples must be at least 1", file=sys.stderr)
        return 2
    if args.timeout <= 0:
        print("rpclat: --timeout must be positive", file=sys.stderr)
        return 2
    try:
        endpoints = load_endpoints(args.endpoints)
    except (OSError, ProbeError) as exc:
        print(f"rpclat: {exc}", file=sys.stderr)
        return 2

    collected = []
    failures = 0
    for endpoint in endpoints:
        try:
            collected.extend(
                probe_endpoint(endpoint, args.samples, args.method, args.timeout)
            )
        except ProbeError as exc:
            failures += 1
            print(f"rpclat: {exc}", file=sys.stderr)
    if not collected:
        print("rpclat: every endpoint failed", file=sys.stderr)
        return 1

    grouped: dict[str, list] = {}
    for sample in collected:
        grouped.setdefault(sample.endpoint, []).append(sample)
    report = {name: summarize(group) for name, group in grouped.items()}
    lag = block_lag(report)
    for name, info in report.items():
        info["lag"] = lag[name]

    if args.db is not None:
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connection = open_store(args.db)
        try:
            store_samples(connection, collected, stamp)
        finally:
            connection.close()

    if args.as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(render_table(report))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(run())
