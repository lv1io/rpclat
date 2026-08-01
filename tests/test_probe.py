import json
import tempfile
import unittest
from pathlib import Path

from rpclat.probe import (
    Endpoint,
    ProbeError,
    Sample,
    block_lag,
    build_request,
    decode_block,
    load_endpoints,
    open_store,
    percentile,
    probe_endpoint,
    store_samples,
    summarize,
)


def write_endpoints(directory: str, text: str) -> Path:
    path = Path(directory) / "endpoints.txt"
    path.write_text(text, encoding="utf-8")
    return path


class LoadEndpointsTest(unittest.TestCase):
    def test_named_and_bare_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = "# comment\nhttp://127.0.0.1:8545\nlocal http://127.0.0.1:8546\n"
            endpoints = load_endpoints(write_endpoints(tmp, text))
        self.assertEqual(
            [item.name for item in endpoints], ["http://127.0.0.1:8545", "local"]
        )
        self.assertEqual(endpoints[1].url, "http://127.0.0.1:8546")

    def test_duplicate_names_rejected(self):
        text = "a http://127.0.0.1:1\nb http://127.0.0.1:2\na http://127.0.0.1:3\n"
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ProbeError):
                load_endpoints(write_endpoints(tmp, text))

    def test_unsupported_scheme_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ProbeError):
                load_endpoints(write_endpoints(tmp, "ws ws://127.0.0.1:8546\n"))

    def test_empty_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ProbeError):
                load_endpoints(write_endpoints(tmp, "# nothing here\n"))


class RequestTest(unittest.TestCase):
    def test_build_request_shape(self):
        body = json.loads(build_request("eth_blockNumber", [], 7))
        self.assertEqual(body["jsonrpc"], "2.0")
        self.assertEqual(body["id"], 7)
        self.assertEqual(body["params"], [])

    def test_decode_hex_block(self):
        payload = b'{"jsonrpc":"2.0","id":1,"result":"0x1f4"}'
        self.assertEqual(decode_block(payload), 500)

    def test_decode_null_result(self):
        payload = b'{"jsonrpc":"2.0","id":1,"result":null}'
        self.assertIsNone(decode_block(payload))

    def test_decode_rpc_error(self):
        payload = b'{"jsonrpc":"2.0","id":1,"error":{"code":-32601}}'
        with self.assertRaises(ProbeError):
            decode_block(payload)

    def test_decode_invalid_json(self):
        with self.assertRaises(ProbeError):
            decode_block(b"not json")


class ProbeEndpointTest(unittest.TestCase):
    def test_samples_use_transport(self):
        calls = []

        def transport(url, body, timeout):
            calls.append((url, timeout))
            return b'{"jsonrpc":"2.0","id":1,"result":"0x10"}'

        endpoint = Endpoint(name="local", url="http://127.0.0.1:8545")
        samples = probe_endpoint(endpoint, 3, timeout=2.0, transport=transport)
        self.assertEqual(len(samples), 3)
        self.assertEqual(samples[0].block, 16)
        self.assertEqual(calls[0], ("http://127.0.0.1:8545", 2.0))
        self.assertTrue(all(sample.latency_ms >= 0 for sample in samples))


class SummaryTest(unittest.TestCase):
    def test_summarize_latency(self):
        samples = [Sample("a", 30.0, 100), Sample("a", 10.0, 101)]
        samples.append(Sample("a", 20.0, 99))
        info = summarize(samples)
        self.assertEqual(info["count"], 3)
        self.assertEqual(info["min_ms"], 10.0)
        self.assertEqual(info["median_ms"], 20.0)
        self.assertEqual(info["p95_ms"], 30.0)
        self.assertEqual(info["block"], 101)

    def test_percentile_empty(self):
        self.assertIsNone(percentile([], 0.95))

    def test_block_lag(self):
        lag = block_lag({"a": {"block": 100}, "b": {"block": 97}, "c": {"block": None}})
        self.assertEqual(lag, {"a": 0, "b": 3, "c": None})


class StoreTest(unittest.TestCase):
    def test_store_samples_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = open_store(Path(tmp) / "probe.db")
            try:
                store_samples(
                    connection, [Sample("a", 12.5, 42)], "2024-05-01T00:00:00+00:00"
                )
                rows = connection.execute(
                    "SELECT endpoint, latency_ms, block FROM samples"
                ).fetchall()
            finally:
                connection.close()
        self.assertEqual(rows, [("a", 12.5, 42)])


if __name__ == "__main__":
    unittest.main()
