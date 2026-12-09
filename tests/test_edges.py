import unittest

from rpclat.probe import Sample, block_lag, percentile, summarize


class PercentileEdgeTest(unittest.TestCase):
    def test_empty_sequence(self):
        self.assertIsNone(percentile([], 0.95))

    def test_single_value(self):
        self.assertEqual(percentile([7.5], 0.95), 7.5)

    def test_upper_rank_clamped(self):
        self.assertEqual(percentile([1.0, 2.0, 3.0], 0.99), 3.0)


class SummarizeEdgeTest(unittest.TestCase):
    def test_missing_blocks_stay_none(self):
        info = summarize([Sample("a", 4.0, None), Sample("a", 6.0, None)])
        self.assertIsNone(info["block"])
        self.assertEqual(info["median_ms"], 5.0)

    def test_lag_ignores_missing_heads(self):
        lag = block_lag({"a": {"block": 10}, "b": {"block": None}})
        self.assertEqual(lag["a"], 0)
        self.assertIsNone(lag["b"])


if __name__ == "__main__":
    unittest.main()
