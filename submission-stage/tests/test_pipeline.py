from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "code"))

from agent import CampaignAgent  # noqa: E402
from evaluation.main import evaluate_row  # noqa: E402
from main import HEADER, generate  # noqa: E402
from tools import EvidenceStore  # noqa: E402


class PipelineTests(unittest.TestCase):
    def test_sample_generates_all_rows_and_exact_header(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.csv"
            generated, count = generate(ROOT, sample=True, output=path)
            self.assertEqual(count, 37)
            text = generated.read_text(encoding="utf-8")
            self.assertEqual(text.splitlines()[0].split(","), HEADER)
            self.assertEqual(len(text.splitlines()) - 1, 37)

    def test_no_allocation_uses_pending_or_failed_secondary(self):
        store = EvidenceStore(ROOT)
        requests = {row["case_id"]: row for row in store.load_requests(sample=True)}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.csv"
            generate(ROOT, sample=True, output=path)
            import csv
            with path.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            for row in rows:
                bundle = store.case_bundle(requests[row["case_id"]])
                by_key = {(x["ad_id"], x["scope"]["scope_id"]): x for x in bundle["candidates"]}
                for allocation in json.loads(row["allocations_json"]):
                    c = by_key[(allocation["ad_variant_id"], allocation["scope"]["scope_id"])]
                    self.assertEqual(c["outcome_status"], "confirmed")
                    self.assertEqual(c["secondary_status"], "confirmed")

    def test_seeded_faults_are_rejected(self):
        store = EvidenceStore(ROOT)
        request = next(
            x for x in store.load_requests(sample=True)
            if any(c["secondary_status"] == "pending" for c in store.case_bundle(x)["candidates"])
        )
        valid = CampaignAgent(ROOT).run(request)
        pending = next(c for c in store.case_bundle(request)["candidates"] if c["secondary_status"] == "pending")
        bad = dict(valid)
        amount = min(1.0, float(pending["cap_usd"]))
        bad["allocations_json"] = [{"ad_variant_id": pending["ad_id"], "scope": {"scope_id": pending["scope"]["scope_id"]}, "allocation_usd": amount}]
        bad["unallocated_budget_usd"] = float(request["budget_usd"]) - amount
        row = {key: json.dumps(bad[key], separators=(",", ":")) if key.endswith("_json") else str(bad[key]) for key in ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]}
        verdict, issues = evaluate_row(row, request, store)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("unsettled" in issue or "secondary" in issue for issue in issues))

    def test_budget_fault_is_rejected(self):
        store = EvidenceStore(ROOT)
        request = next(x for x in store.load_requests(sample=True) if float(x["budget_usd"]) > 0)
        valid = CampaignAgent(ROOT).run(request)
        bad = dict(valid)
        bad["unallocated_budget_usd"] = 0
        row = {key: json.dumps(bad[key], separators=(",", ":")) if key.endswith("_json") else str(bad[key]) for key in ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]}
        verdict, issues = evaluate_row(row, request, store)
        self.assertEqual(verdict, "FAIL")
        self.assertTrue(any("reconcile" in issue for issue in issues))


if __name__ == "__main__":
    unittest.main()
