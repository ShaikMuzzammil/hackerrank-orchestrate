"""The 37 published worked examples: allocations, unallocated budget and metric values must agree."""
from __future__ import annotations

import csv
import json
import unittest

from tests.helpers import DATASET, REQUIRES_DATASET, requests, store

SAMPLE = DATASET / "sample_output.csv"


@REQUIRES_DATASET
class TestWorkedExamples(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from agent.orchestrator import run_case
        st = store()
        with open(SAMPLE, newline="", encoding="utf-8") as f:
            cls.req_rows = {r["case_id"]: r for r in csv.DictReader(f)}
        cls.got = {}
        for req in requests("sample_marketing_requests.csv"):
            cls.got[req["case_id"]] = run_case(st, req, llm=None, trace_dir=None, mode="offline")[0]

    def test_all_examples_are_covered(self):
        self.assertEqual(len(self.got), 37)
        self.assertEqual(set(self.got), set(self.req_rows))

    def test_allocations_and_unallocated_budget_match(self):
        for cid, row in self.got.items():
            exp = self.req_rows[cid]
            got_alloc = sorted((a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2))
                               for a in json.loads(row["allocations_json"]))
            exp_alloc = sorted((a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2))
                               for a in json.loads(exp["allocations_json"]))
            self.assertEqual(got_alloc, exp_alloc, cid)
            self.assertAlmostEqual(float(row["unallocated_budget_usd"]), float(exp["unallocated_budget_usd"]), places=2, msg=cid)

    def test_metric_values_and_statuses_match(self):
        for cid, row in self.got.items():
            exp = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in json.loads(self.req_rows[cid]["decision_metrics_json"])}
            got = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in json.loads(row["decision_metrics_json"])}
            for key, em in exp.items():
                self.assertIn(key, got, f"{cid}: metric {key} missing")
                for part in ("primary", "secondary"):
                    ev, gv = em[part].get("value"), got[key][part].get("value")
                    self.assertEqual(ev is None, gv is None, f"{cid} {key} {part}")
                    if ev is not None:
                        self.assertAlmostEqual(float(ev), float(gv), delta=0.011, msg=f"{cid} {key} {part}")
                    self.assertEqual(em[part].get("status"), got[key][part].get("status"), f"{cid} {key} {part}")

    def test_completed_studies_are_reported_as_analyzed(self):
        for cid, row in self.got.items():
            exp_ids = {c["comparison_id"] for c in json.loads(self.req_rows[cid]["comparisons_json"]) if c["status"] == "analyzed"}
            got_ids = {c["comparison_id"] for c in json.loads(row["comparisons_json"]) if c["status"] == "analyzed"}
            self.assertEqual(got_ids, exp_ids, cid)


if __name__ == "__main__":
    unittest.main()
