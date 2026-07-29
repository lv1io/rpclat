"""Latency and block-freshness probing for JSON-RPC endpoints."""

from __future__ import annotations

import json
import sqlite3
import statistics
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

DEFAULT_METHOD = "eth_blockNumber"
Transport = Callable[[str, bytes, float], bytes]


class ProbeError(RuntimeError):
    """Raised when an endpoint line or reply cannot be understood."""


@dataclass(frozen=True)
class Endpoint:
    """A named JSON-RPC URL."""

    name: str
    url: str


@dataclass(frozen=True)
class Sample:
    """One request and response cycle against an endpoint."""

    endpoint: str
    latency_ms: float
    block: int | None


def load_endpoints(path: Path) -> list[Endpoint]:
    """Read name/url pairs or bare URLs from a text file."""
    endpoints: list[Endpoint] = []
    seen: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 1:
            name = url = parts[0]
        elif len(parts) == 2:
            name, url = parts
        else:
            raise ProbeError(f"bad endpoint line: {line!r}")
        if not url.startswith(("http://", "https://")):
            raise ProbeError(f"unsupported scheme: {url!r}")
        if name in seen:
            raise ProbeError(f"duplicate endpoint name: {name}")
        seen.add(name)
        endpoints.append(Endpoint(name=name, url=url))
    if not endpoints:
        raise ProbeError(f"no endpoints listed in {path}")
    return endpoints


def build_request(method: str, params: Sequence[object], req_id: int) -> bytes:
    """Encode a JSON-RPC 2.0 request body."""
    body = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": list(params)}
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def decode_block(payload: bytes) -> int | None:
    """Extract a hex block quantity from a JSON-RPC reply."""
    try:
        reply = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProbeError(f"invalid JSON reply: {exc}") from exc
    if not isinstance(reply, dict):
        raise ProbeError("reply is not a JSON object")
    if reply.get("error"):
        raise ProbeError(f"rpc error: {reply['error']}")
    result = reply.get("result")
    if not isinstance(result, str) or not result.startswith("0x"):
        return None
    try:
        return int(result, 16)
    except ValueError as exc:
        raise ProbeError(f"bad hex quantity: {result!r}") from exc


def http_transport(url: str, body: bytes, timeout: float) -> bytes:
    """POST a request body and return the raw response bytes."""
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def probe_endpoint(
    endpoint: Endpoint,
    samples: int,
    method: str = DEFAULT_METHOD,
    timeout: float = 5.0,
    transport: Transport = http_transport,
) -> list[Sample]:
    """Run sequential requests and record latency for each call."""
    results: list[Sample] = []
    for index in range(samples):
        body = build_request(method, [], index + 1)
        started = time.perf_counter()
        try:
            payload = transport(endpoint.url, body, timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProbeError(f"{endpoint.name}: request failed: {exc}") from exc
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        block = decode_block(payload) if method == DEFAULT_METHOD else None
        results.append(Sample(endpoint.name, round(elapsed_ms, 2), block))
    return results


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Nearest-rank percentile over an already sorted sequence."""
    if not values:
        return None
    rank = max(1, round(fraction * len(values) + 0.5))
    return round(values[min(rank, len(values)) - 1], 2)


def summarize(samples: Sequence[Sample]) -> dict[str, object]:
    """Reduce samples to count, latency percentiles, and best block."""
    latencies = sorted(sample.latency_ms for sample in samples)
    blocks = [sample.block for sample in samples if sample.block is not None]
    return {
        "count": len(latencies),
        "min_ms": latencies[0] if latencies else None,
        "median_ms": round(statistics.median(latencies), 2) if latencies else None,
        "p95_ms": percentile(latencies, 0.95),
        "block": max(blocks) if blocks else None,
    }


def block_lag(summaries: dict[str, dict[str, object]]) -> dict[str, int | None]:
    """Distance from each endpoint head to the highest head in the run."""
    heads = {name: info.get("block") for name, info in summaries.items()}
    known = [head for head in heads.values() if isinstance(head, int)]
    if not known:
        return {name: None for name in heads}
    best = max(known)
    return {
        name: (best - head) if isinstance(head, int) else None
        for name, head in heads.items()
    }


SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    endpoint TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    block INTEGER,
    recorded_at TEXT NOT NULL
)
"""


def open_store(path: Path) -> sqlite3.Connection:
    """Open or create the sample history database."""
    connection = sqlite3.connect(path)
    connection.execute(SCHEMA)
    connection.commit()
    return connection


def store_samples(
    connection: sqlite3.Connection,
    samples: Sequence[Sample],
    recorded_at: str,
) -> None:
    """Append samples to the history table."""
    connection.executemany(
        "INSERT INTO samples (endpoint, latency_ms, block, recorded_at) VALUES (?, ?, ?, ?)",
        [(s.endpoint, s.latency_ms, s.block, recorded_at) for s in samples],
    )
    connection.commit()
