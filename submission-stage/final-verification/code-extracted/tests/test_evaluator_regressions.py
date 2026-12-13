"""Regression checks for request grounding, priced test slots, and citation retention."""
from __future__ import annotations

import unittest
import json

from agent.orchestrator import complete_row_evidence, run_case
from evaluation.evaluator_lib import Review, _comparisons, _request_rules
from tests.helpers import REQUIRES_DATASET, requests, store
from tools.report import merge_evidence


class TestRequestRuleGrounding(unittest.TestCase):
    def test_dates_and_spelled_out_slot_terms_are_not_false_alarms(self):
        req = {"case_id": "case_1", "question": "Start January 28. Use $22 media per arm and a $6 setup fee. "
               "Each arm books 15 people, 34 are available, 18 can be assigned per day. Allow two days after delivery; result by January 31.",
               "as_of": "2026-01-27", "decision_deadline": "", "budget_usd": 100,
               "outcome_value_usd": None, "incentive_cost_usd": None, "secondary_limit_pct": 12}
        pack = {"brief": {"raw": ""}, "placements": []}
        slot = {"media_per_arm_usd": 22, "setup_fee_usd": 6, "required_per_arm": 15,
                "available_per_arm": 34, "assigned_per_arm_per_day": 18, "review_days": 2,
                "start_date": "2026-01-28", "result_deadline": "2026-01-31"}
        review = Review("case_1")
        _request_rules(req, pack, {"test_slots": [slot]}, review)
        self.assertEqual(review.findings, [])

    def test_hallucinated_slot_price_is_still_flagged(self):
        req = {"case_id": "case_1", "question": "Media is $22 per arm.", "as_of": "2026-01-27",
               "decision_deadline": "", "budget_usd": 100, "outcome_value_usd": None,
               "incentive_cost_usd": None, "secondary_limit_pct": 12}
        review = Review("case_1")
        _request_rules(req, {"brief": {"raw": ""}, "placements": []},
                       {"test_slots": [{"media_per_arm_usd": 35}]}, review)
        self.assertTrue(any("35" in finding[2] for finding in review.findings))

    def test_no_setup_charge_is_grounded_as_zero(self):
        req = {"case_id": "case_1", "question": "Start December 10. Media is $23 per arm with no setup charge. "
               "Book 19 per arm, 24 are available, deliver 21 per day and allow two days after delivery.",
               "as_of": "2026-12-09", "decision_deadline": "", "budget_usd": 100,
               "outcome_value_usd": None, "incentive_cost_usd": None, "secondary_limit_pct": 8}
        slot = {"media_per_arm_usd": 23, "setup_fee_usd": 0, "required_per_arm": 19,
                "available_per_arm": 24, "assigned_per_arm_per_day": 21, "review_days": 2,
                "start_date": "2026-12-10"}
        review = Review("case_1")
        _request_rules(req, {"brief": {"raw": ""}, "placements": []}, {"test_slots": [slot]}, review)
        self.assertEqual(review.findings, [])


class TestPricedSlotEvaluation(unittest.TestCase):
    def test_named_total_cost_slot_is_checked_against_its_quote(self):
        slots = [
            {"name": "Standard", "total_cost_usd": 28, "required_per_arm": 24,
             "available_per_arm": 30, "assigned_per_arm_per_day": 12, "start_date": "2026-02-22",
             "review_days": 2, "result_deadline": "2026-02-25"},
            {"name": "Accelerated", "total_cost_usd": 22, "required_per_arm": 16,
             "available_per_arm": 17, "assigned_per_arm_per_day": 16, "start_date": "2026-02-22",
             "review_days": 2, "result_deadline": "2026-02-25"},
        ]
        proposal = {"status": "proposed", "slot_name": "Accelerated", "arms": ["A", "B"],
                    "varied": ["opening copy"], "held_fixed": ["audience"], "decision_rule": "Switch if better.",
                    "estimated_cost_usd": 22, "available_for_test_usd": 30, "fits_budget": True,
                    "fits_deadline": True, "result_date": "2026-02-25"}
        req = {"case_id": "case_1", "question": "", "as_of": "2026-02-22", "budget_usd": 100}
        review = Review("case_1")
        _comparisons(None, req, {"test_slot": slots[0], "test_slots": slots}, [proposal], {}, "2026-02-22", 30, review)
        self.assertEqual(review.findings, [])


class TestEvidenceMerge(unittest.TestCase):
    def test_required_citations_are_restored_without_dropping_model_choices(self):
        merged = merge_evidence(
            [{"source_id": "scope_1", "detail": "Required placement."},
             {"source_id": "secondary-report_1", "detail": "Supporting report."}],
            [{"source_id": "case_1", "detail": "Request."}, {"source_id": "scope_1", "detail": "Model-selected scope."}],
        )
        self.assertEqual([e["source_id"] for e in merged], ["case_1", "scope_1", "secondary-report_1"])
        self.assertEqual(merged[1]["detail"], "Model-selected scope.")


@REQUIRES_DATASET
class TestTraceReplayEvidence(unittest.TestCase):
    def test_resume_rebuild_restores_missing_catalog_citations(self):
        st = store()
        reqs = {r["case_id"]: r for r in requests()}
        required = {"case_241": "secondary-report_2155", "case_435": "secondary-report_2276",
                    "case_588": "ab-test_588"}
        for case_id, source_id in required.items():
            with self.subTest(case_id=case_id):
                row, _ = run_case(st, reqs[case_id], llm=None, trace_dir=None, mode="offline")
                evidence = [e for e in json.loads(row["evidence_refs_json"]) if e["source_id"] != source_id]
                row["evidence_refs_json"] = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
                rebuilt, restored = complete_row_evidence(st, reqs[case_id], row)
                ids = {e["source_id"] for e in json.loads(rebuilt["evidence_refs_json"])}
                self.assertIn(source_id, ids)
                self.assertEqual(restored, 1)


if __name__ == "__main__":
    unittest.main()
