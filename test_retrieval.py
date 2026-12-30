import unittest
import json
from pathlib import Path
from retrieval import Index, metrics, fuse, evaluate


class RetrievalTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("fixtures.json").read_text(encoding="utf8"))
        self.index = Index(self.data["documents"])

    def test_filter_before_ranking(self):
        for roles in [[], ["unknown"]]:
            self.assertFalse(any(self.index.search(roles, "差旅", ["闭合"]).values()))
        result = self.index.search(["staff"], "差旅报销电子发票", ["短柄"])
        self.assertEqual(result["rrf"], ["guide"])
        self.assertEqual(result["attributes"], [])

    def test_tombstone_and_update_survive_late_delivery(self):
        events = self.data["documents"]
        other = Index(events[::-1] + events)
        self.assertEqual(other.latest, self.index.latest)
        self.assertFalse(other.search(["staff"], "旧版签字单", [])["rrf"])

    def test_conflict(self):
        with self.assertRaises(ValueError):
            Index([["x", 1, "reader", "a", []], ["x", 1, "reader", "b", []]])

    def test_fusion(self):
        self.assertEqual(fuse(["x", "y"], ["y"]), ["y", "x"])
        self.assertEqual(fuse([], ["y"]), ["y"])

    def test_scores(self):
        result = metrics(["a", "b", "c"], ["b", "c"], 2)
        self.assertEqual(result["recall"], .5)
        self.assertAlmostEqual(result["ndcg"], .3868528, places=6)
        self.assertEqual(result["rr"], .5)
        self.assertFalse(any(metrics([], ["a"]).values()))

    def test_attribution_and_counterexample(self):
        rows = {(r["case"], r["mode"]): r for r in evaluate(self.data)}
        self.assertEqual(rows["receipt", "rrf"]["ranking"], ["guide@2"])
        self.assertEqual(rows["cap-closed", "rrf"]["ranking"][0], "b@1")
        self.assertEqual(rows["wrong-attribute", "bm25"]["hit1"], 1)
        self.assertEqual(rows["wrong-attribute", "rrf"]["hit1"], 0)
