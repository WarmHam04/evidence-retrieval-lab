import json
from pathlib import Path
import unittest

from ablation import EnterpriseAblationIndex, evaluate_ablation, expand_roles


class EnterpriseAblationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = json.loads(Path(__file__).with_name("ablation_fixtures.json").read_text(encoding="utf-8"))
        cls.index = EnterpriseAblationIndex(cls.bundle)

    def test_three_tier_org_and_multirole_union_visibility(self):
        h = self.bundle["hierarchy"]
        self.assertEqual(expand_roles([], h), set())
        self.assertEqual(expand_roles(["th_county"], h), {"th_county", "staff"})
        self.assertEqual(expand_roles(["gz_city"], h), {"gz_city", "th_county", "staff"})
        self.assertEqual(expand_roles(["gd_prov"], h), {"gd_prov", "gz_city", "th_county", "staff"})
        self.assertEqual(expand_roles(["gz_city", "finance"], h),
                         {"gz_city", "th_county", "staff", "finance"})
        # Deleted tombstone doc_removed@2 must never appear in visible docs.
        visible_keys = {d.key for d in self.index.visible_docs(["gd_prov", "finance", "lab"])}
        self.assertNotIn("doc_removed", visible_keys)

    def test_three_stage_hybrid_improves_over_single_channel_and_plain_rrf(self):
        report = evaluate_ablation(self.bundle)
        summary = report["summary"]
        self.assertEqual(summary["three_stage_hybrid"]["queries"], 17)
        self.assertGreater(summary["three_stage_hybrid"]["hit1_count"], summary["body_bm25"]["hit1_count"])
        self.assertGreater(summary["three_stage_hybrid"]["hit1_count"], summary["plain_rrf"]["hit1_count"])
        self.assertGreater(summary["three_stage_hybrid"]["mrr"], summary["plain_rrf"]["mrr"])

        by_case = {(r["id"], r["mode"]): r for r in report["rows"]}
        # Exact document number query surfaces doc_archive_rule@1 first under 3-stage hybrid (body BM25 misses code).
        self.assertEqual(by_case["q02_doc_code_exact", "body_bm25"]["hit1"], 0)
        self.assertEqual(by_case["q02_doc_code_exact", "three_stage_hybrid"]["top3"][0], "doc_archive_rule@1")
        # Alias + title shingle disambiguates travel invoice SOP from office-supplies distractor.
        self.assertEqual(by_case["q01_alias_invoice", "three_stage_hybrid"]["top3"][0], "doc_travel@2")
        # Counterexample: over-triggering alias "作废 -> 撤回归档" pulls doc_archive_rule@1 ahead of doc_travel@2.
        self.assertEqual(by_case["q17_alias_overtrigger", "three_stage_hybrid"]["hit1"], 0)
