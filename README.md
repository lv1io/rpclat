# rpclat

Probe JSON-RPC endpoints for round-trip latency and chain-head freshness.

## Context

Public RPC providers drift apart in both speed and head height. A short probe
run shows which endpoint answers fastest and which one is lagging behind,
using nothing beyond the Python standard library.

## Behaviour

- Reads one endpoint per line from a text file.
- Accepts `name url` pairs or bare URLs; `#` starts a comment line.
- Sends `--samples` sequential requests per endpoint, five by default.
- Reports min, median, and p95 latency in milliseconds.
- Reads block height from `eth_blockNumber` and reports lag against the
  highest head in the run.
- Appends raw samples to SQLite when `--db` is given.
- Exits 2 on bad input, 1 if any endpoint fails, 0 when all succeed.

## Usage

```console
$ cat endpoints.txt
local   http://127.0.0.1:8545
gateway https://rpc-a.gateway.test
$ python -m rpclat endpoints.txt --samples 5
endpoint  n  min_ms  median_ms  p95_ms   block  lag
local     5   11.20      12.05   14.80  19000412    0
gateway   5   88.40     102.70  131.25  19000409    3
```

Add `--json` for a machine-readable report or `--db probe.db` to keep
a history of every sample.

## Caveats

- Each sample is a single sequential request with no warm-up round.
- Freshness assumes the endpoint serves `eth_blockNumber`.
- There are no retries; one failed request drops that endpoint from the run.

## Tests

```console
python -m unittest discover -s tests -v
```

Source: https://github.com/lv1io/rpclat
