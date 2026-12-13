"""The output contract: exact header, valid JSON cells, statuses and evidence ids, on all 500 scored requests.

These tests run the agent with the tools alone (no model service), so they check the parts that must
hold for every plan regardless of how the wording was produced.
"""
from __future__ import annotations

import csv
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

from tests.helpers import CODE, REQUIRES_DATASET, requests, store

COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json",
           "comparisons_json", "evidence_refs_json", "rationale"]
STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
PLACEHOLDERS = ("TODO", "XXX", "NaN", "undefined", "None", "【", "**", "lorem")


def rows_offline(st, reqs):
    from agent.orchestrator import run_case
    return [run_case(st, req, llm=None, trace_dir=None, mode="offline")[0] for req in reqs]


@REQUIRES_DATASET
class TestOutputContract(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        st = store()
        cls.reqs = requests()
        cls.rows = rows_offline(st, cls.reqs)
        cls.by_id = {r["case_id"]: r for r in cls.rows}

    def row(self, case_id):
        return self.by_id[case_id]

    def test_header_and_ids(self):
        from agent.orchestrator import COLUMNS as AGENT_COLUMNS
        self.assertEqual(list(self.rows[0].keys()), COLUMNS)
        self.assertEqual(AGENT_COLUMNS, COLUMNS)
        self.assertEqual(len(self.rows), 500)
        self.assertEqual({r["case_id"] for r in self.rows}, {r["case_id"] for r in self.reqs})

    def test_every_json_cell_parses(self):
        for r in self.rows:
            for col in ("allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json",
                        "evidence_refs_json"):
                value = json.loads(r[col])
                self.assertIsInstance(value, list, f"{r['case_id']} {col}")

    def test_allocations_shape(self):
        for r in self.rows:
            for a in json.loads(r["allocations_json"]):
                self.assertEqual(set(a), {"ad_variant_id", "scope", "allocation_usd"}, r["case_id"])
                self.assertEqual(set(a["scope"]), {"scope_id"})
                self.assertRegex(a["ad_variant_id"], r"^ad_\d+$")
                self.assertRegex(a["scope"]["scope_id"], r"^scope_\d+$")
                self.assertIsInstance(a["allocation_usd"], (int, float))
                self.assertGreater(a["allocation_usd"], 0)
            self.assertRegex(r["unallocated_budget_usd"], r"^\d+(\.\d{1,2})?$")

    def test_metric_entries(self):
        for r in self.rows:
            for m in json.loads(r["decision_metrics_json"]):
                self.assertIn("ad_variant_id", m)
                self.assertIn("scope", m)
                for part in ("primary", "secondary"):
                    entry = m[part]
                    self.assertIn(entry["status"], STATUSES, f"{r['case_id']} {part} {entry}")
                    self.assertTrue(entry["name"] and entry["unit"], f"{r['case_id']} {part}")
                    if entry["status"] == "confirmed":
                        self.assertIsNotNone(entry["value"], f"{r['case_id']} {part}")
                sec = m["secondary"]
                self.assertIn(sec["operator"], ("<=", ">="))
                self.assertIn(sec["meets_limit"], (True, False, None))

    def test_comparisons_shape(self):
        for r in self.rows:
            for c in json.loads(r["comparisons_json"]):
                self.assertIn(c["status"], ("analyzed", "proposed"))
                self.assertIsInstance(c["arms"], list)
                self.assertIsInstance(c["varied"], list)
                self.assertIsInstance(c["held_fixed"], list)
                self.assertTrue(c["varied"] and c["held_fixed"], r["case_id"])
                if c["status"] == "analyzed":
                    self.assertRegex(c["comparison_id"], r"^ab-test_\d+$")
                    self.assertTrue(c["finding"], r["case_id"])
                    self.assertNotIn("decision_rule", c)
                else:
                    self.assertIsNone(c["comparison_id"])
                    self.assertTrue(c["decision_rule"], r["case_id"])

    def test_proposed_tests_carry_cost_budget_and_deadline_when_priced(self):
        priced = 0
        for r in self.rows:
            for c in json.loads(r["comparisons_json"]):
                if c["status"] == "proposed" and "estimated_cost_usd" in c:
                    # a request that prices its test gets the cost of both arms, the money left and the budget verdict
                    priced += 1
                    self.assertIn("available_for_test_usd", c)
                    self.assertIn("fits_budget", c)
                    self.assertLessEqual(c["estimated_cost_usd"], c["available_for_test_usd"] + 1e-9) if c["fits_budget"] else None
                    self.assertEqual(c["fits_budget"], c["estimated_cost_usd"] <= c["available_for_test_usd"] + 1e-9)
                    if "result_date" in c:
                        # "fits_deadline only when the request gives a deadline for the test result"
                        self.assertEqual("fits_deadline" in c, "result_deadline" in c)
                        if "fits_deadline" in c:
                            self.assertEqual(c["fits_deadline"], c["result_date"] <= c["result_deadline"])
                        self.assertIn("sample_size_per_arm", c)
        self.assertGreaterEqual(priced, 15)

    def test_creative_recommendations_shape(self):
        for r in self.rows:
            for rec in json.loads(r["creative_recommendations_json"]):
                self.assertIn("element", rec)
                self.assertTrue(rec["proposed_change"], r["case_id"])
                self.assertIn("reference", rec)
                if rec.get("ad_variant_id") is not None:
                    self.assertRegex(rec["ad_variant_id"], r"^ad_\d+$")

    def test_evidence_ids_exist_and_details_are_filled(self):
        from tools.evidence import build_catalog, build_pack
        st = store()
        for req in self.reqs:
            r = self.row(req["case_id"])
            catalog = {c["source_id"] for c in build_catalog(st, build_pack(st, req))}
            refs = json.loads(r["evidence_refs_json"])
            self.assertTrue(refs, req["case_id"])
            for e in refs:
                self.assertIn(e["source_id"], catalog, f"{req['case_id']} unknown evidence id {e['source_id']}")
                self.assertTrue(e["detail"].strip(), f"{req['case_id']} empty detail")
            self.assertEqual(len({e["source_id"] for e in refs}), len(refs), f"{req['case_id']} duplicate evidence")

    def test_rationale(self):
        for r in self.rows:
            text = r["rationale"]
            self.assertTrue(text.strip(), r["case_id"])
            for mark in PLACEHOLDERS:
                self.assertNotIn(mark, text, f"{r['case_id']} contains {mark}")
            self.assertNotRegex(text, r"\bNone\b|\bnan\b")

    def test_written_file_is_utf8_with_lf_and_compact_json(self):
        from main import write_output
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            write_output(str(path), self.rows[:5])
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw)
            raw.decode("utf-8")
            text = raw.decode("utf-8")
        first = text.splitlines()[0]
        self.assertEqual(first, ",".join(COLUMNS))
        self.assertIn('"[]"' if '"[]"' in text else "[]", text)
        self.assertNotIn(", ", text.split("\n")[1].split('","')[0])  # compact JSON inside the first cell


if __name__ == "__main__":
    unittest.main()
