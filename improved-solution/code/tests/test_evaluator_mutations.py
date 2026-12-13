"""Mutation checks proving the independent evaluator rejects representative faults."""
from __future__ import annotations

import copy
import json
import unittest

from evaluation.evaluator_lib import (
    Review, _booking_rules, _caps, _scope_caps, check_case, contract_checks,
    known_source_ids, load_traces, publication_dates, relevant_source_ids,
)
from tests.helpers import CODE, REQUIRES_DATASET, requests, store
from tools.evidence import build_pack


@REQUIRES_DATASET
class TestEvaluatorMutations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = store()
        cls.requests = {r["case_id"]: r for r in requests()}
        cls.traces = load_traces(CODE / "traces")
        cls.known = known_source_ids(cls.store)
        cls.published = publication_dates(cls.store)

    @classmethod
    def case(cls, case_id):
        trace = copy.deepcopy(cls.traces[case_id])
        row = copy.deepcopy(trace["row"])
        return cls.requests[case_id], row, trace, build_pack(cls.store, cls.requests[case_id])

    @classmethod
    def findings(cls, case_id, row=None, trace=None):
        req, original, original_trace, pack = cls.case(case_id)
        row = copy.deepcopy(row if row is not None else original)
        trace = copy.deepcopy(trace if trace is not None else original_trace)
        review = Review(case_id)
        contract_checks([row], review)
        check_case(cls.store, req, row, pack, trace, cls.known, review)
        return review.findings

    def test_clean_baseline_case_has_no_findings(self):
        self.assertEqual(self.findings("case_100"), [])

    def test_over_budget_allocation_is_rejected(self):
        _, row, _, _ = self.case("case_100")
        allocations = json.loads(row["allocations_json"])
        allocations[0]["allocation_usd"] += 1
        row["allocations_json"] = json.dumps(allocations)
        self.assertTrue(any(check == "budget" for _, check, _ in self.findings("case_100", row)))

    def test_ad_outside_this_case_is_rejected(self):
        _, row, _, _ = self.case("case_100")
        allocations = json.loads(row["allocations_json"])
        allocations[0]["ad_variant_id"] = "ad_999999"
        row["allocations_json"] = json.dumps(allocations)
        self.assertTrue(any(check == "eligibility" for _, check, _ in self.findings("case_100", row)))

    def test_per_ad_cap_mutation_is_rejected(self):
        req, row, trace, pack = self.case("case_100")
        allocations = json.loads(row["allocations_json"])
        allocations[0]["allocation_usd"] += 1
        review = Review("case_100")
        placements = {(p["ad_id"], p["scope_id"]): p for p in pack["placements"]}
        _caps(req, pack, trace["directive"], allocations, placements, review)
        self.assertTrue(any(check == "ad limit" for _, check, _ in review.findings))

    def test_scope_cap_mutation_is_rejected(self):
        _, _, _, pack = self.case("case_100")
        scope_id = pack["scopes"][0]["scope_id"]
        review = Review("case_100")
        _scope_caps(pack, {scope_id: float(pack["scopes"][0]["max_spend_usd"]) + 1}, review)
        self.assertTrue(any(check == "spend cap" for _, check, _ in review.findings))

    def test_shared_cap_across_ads_is_rejected(self):
        req, row, trace, pack = self.case("case_143")
        trace["directive"]["shared_caps"][-1]["cap_usd"] = 144
        allocations = json.loads(row["allocations_json"])
        review = Review("case_143")
        placements = {(p["ad_id"], p["scope_id"]): p for p in pack["placements"]}
        _caps(req, pack, trace["directive"], allocations, placements, review)
        self.assertTrue(any(check == "shared cap" for _, check, _ in review.findings))

    def test_partial_signed_booking_block_is_rejected(self):
        req, row, trace, pack = self.case("case_54")
        allocations = json.loads(row["allocations_json"])
        self.assertTrue(allocations)
        allocation = allocations[0]
        allocation["allocation_usd"] /= 2
        review = Review("case_54")
        _booking_rules(req, pack, trace["directive"], allocations, review)
        self.assertTrue(any(check == "booking block" for _, check, _ in review.findings))

    def test_fixed_option_mix_not_in_menu_is_rejected(self):
        req, row, trace, pack = self.case("case_293")
        allocations = json.loads(row["allocations_json"])
        allocations[0]["allocation_usd"] -= 1
        allocations[1]["allocation_usd"] += 1
        review = Review("case_293")
        _booking_rules(req, pack, trace["directive"], allocations, review)
        self.assertTrue(any(check == "fixed options" for _, check, _ in review.findings))

    def test_primary_metric_value_is_recomputed(self):
        _, row, _, _ = self.case("case_100")
        metrics = json.loads(row["decision_metrics_json"])
        metrics[0]["primary"]["value"] += 1
        row["decision_metrics_json"] = json.dumps(metrics)
        self.assertTrue(any(check == "metrics" and "primary metric value" in msg
                            for _, check, msg in self.findings("case_100", row)))

    def test_wrong_primary_metric_name_is_rejected(self):
        _, row, _, _ = self.case("case_100")
        metrics = json.loads(row["decision_metrics_json"])
        metrics[0]["primary"]["name"] = "click_through_rate"
        row["decision_metrics_json"] = json.dumps(metrics)
        self.assertTrue(any(check == "metrics" and "primary metric name" in msg
                            for _, check, msg in self.findings("case_100", row)))

    def test_secondary_guardrail_metric_is_recomputed(self):
        _, row, _, _ = self.case("case_100")
        metrics = json.loads(row["decision_metrics_json"])
        metrics[0]["secondary"]["value"] = 99
        row["decision_metrics_json"] = json.dumps(metrics)
        self.assertTrue(any(check == "metrics" for _, check, _ in self.findings("case_100", row)))

    def test_secondary_operator_mutation_is_rejected(self):
        _, row, _, _ = self.case("case_100")
        metrics = json.loads(row["decision_metrics_json"])
        metrics[0]["secondary"]["operator"] = ">="
        row["decision_metrics_json"] = json.dumps(metrics)
        self.assertTrue(any(check == "metrics" and "secondary operator" in msg
                            for _, check, msg in self.findings("case_100", row)))

    def test_future_dated_citation_is_rejected(self):
        case_id = "case_100"
        req, row, _, _ = self.case(case_id)
        future = next((sid for sid, when in self.published.items() if when and when > req["as_of"]), None)
        self.assertIsNotNone(future, "dataset must contain at least one post-cutoff source")
        evidence = json.loads(row["evidence_refs_json"])
        evidence[0]["source_id"] = future
        row["evidence_refs_json"] = json.dumps(evidence)
        self.assertTrue(any(check == "cutoff" for _, check, _ in self.findings(case_id, row)))

    def test_nonexistent_citation_is_rejected(self):
        _, row, _, _ = self.case("case_100")
        evidence = json.loads(row["evidence_refs_json"])
        evidence[0]["source_id"] = "source_that_does_not_exist"
        row["evidence_refs_json"] = json.dumps(evidence)
        self.assertTrue(any(check == "citations" for _, check, _ in self.findings("case_100", row)))

    def test_citation_from_an_unrelated_case_is_rejected(self):
        _, row, _, pack = self.case("case_100")
        other = next(sid for sid in self.known if sid not in relevant_source_ids(pack, self.store)
                     and sid not in self.requests)
        evidence = json.loads(row["evidence_refs_json"])
        evidence[0]["source_id"] = other
        row["evidence_refs_json"] = json.dumps(evidence)
        self.assertTrue(any(check == "citations" and "not part of the evidence" in msg
                            for _, check, msg in self.findings("case_100", row)))

    def test_null_for_measured_outcomes_is_rejected(self):
        _, row, _, _ = self.case("case_100")
        metrics = json.loads(row["decision_metrics_json"])
        metrics[0]["qualifying_outcomes"] = None
        row["decision_metrics_json"] = json.dumps(metrics)
        self.assertTrue(any(check == "metrics" for _, check, _ in self.findings("case_100", row)))

    def test_measured_zero_changed_to_null_is_rejected_even_for_unfunded_options(self):
        _, row, _, _ = self.case("case_109")
        metrics = json.loads(row["decision_metrics_json"])
        item = next(m for m in metrics if m.get("qualifying_outcomes") == 0)
        item["qualifying_outcomes"] = None
        row["decision_metrics_json"] = json.dumps(metrics)
        self.assertTrue(any(check == "metrics" for _, check, _ in self.findings("case_109", row)))

    def test_budget_reconciliation_mutation_is_rejected(self):
        _, row, _, _ = self.case("case_113")
        row["unallocated_budget_usd"] = "0"
        self.assertTrue(any(check == "budget" for _, check, _ in self.findings("case_113", row)))

    def test_missing_and_duplicate_rows_are_rejected(self):
        _, row, _, _ = self.case("case_100")
        missing = Review("case_100")
        contract_checks([], missing)
        duplicate = Review("case_100")
        contract_checks([row, copy.deepcopy(row)], duplicate)
        self.assertTrue(any(check == "contract" for _, check, _ in missing.findings))
        self.assertTrue(any(check == "contract" for _, check, _ in duplicate.findings))

    def test_corrupt_json_cell_is_rejected(self):
        _, row, _, _ = self.case("case_100")
        row["allocations_json"] = "{not json"
        review = Review("case_100")
        contract_checks([row], review)
        self.assertTrue(any(check == "contract" for _, check, _ in review.findings))

    def test_proposed_test_cannot_be_marked_analyzed_without_a_stored_test(self):
        case_id, row, trace = self._priced_proposal()
        comparisons = json.loads(row["comparisons_json"])
        proposal = next(c for c in comparisons if c.get("status") == "proposed")
        proposal["status"] = "analyzed"
        proposal["comparison_id"] = "comparison_that_does_not_exist"
        row["comparisons_json"] = json.dumps(comparisons)
        self.assertTrue(any(check == "comparisons" for _, check, _ in self.findings(case_id, row, trace)))

    def test_unrecognized_test_status_is_rejected(self):
        case_id, row, trace = self._priced_proposal()
        comparisons = json.loads(row["comparisons_json"])
        proposal = next(c for c in comparisons if c.get("status") == "proposed")
        proposal["status"] = "completed"
        row["comparisons_json"] = json.dumps(comparisons)
        self.assertTrue(any(check == "comparisons" for _, check, _ in self.findings(case_id, row, trace)))

    def test_underpriced_test_proposal_is_rejected(self):
        case_id, row, trace = self._priced_proposal()
        comparisons = json.loads(row["comparisons_json"])
        proposal = next(c for c in comparisons if c.get("status") == "proposed" and c.get("estimated_cost_usd") is not None)
        proposal["estimated_cost_usd"] = 1
        row["comparisons_json"] = json.dumps(comparisons)
        self.assertTrue(any(check == "test arithmetic" for _, check, _ in self.findings(case_id, row, trace)))

    def test_test_result_after_deadline_is_rejected(self):
        case_id, row, trace = self._priced_proposal()
        comparisons = json.loads(row["comparisons_json"])
        proposal = next(c for c in comparisons if c.get("status") == "proposed" and c.get("result_date"))
        proposal["result_date"] = "2099-01-01"
        row["comparisons_json"] = json.dumps(comparisons)
        self.assertTrue(any(check == "test arithmetic" for _, check, _ in self.findings(case_id, row, trace)))

    def _priced_proposal(self):
        for case_id, trace in self.traces.items():
            row = trace.get("row") or {}
            try:
                comparisons = json.loads(row.get("comparisons_json") or "[]")
            except ValueError:
                continue
            if any(c.get("status") == "proposed" and c.get("estimated_cost_usd") is not None
                   and c.get("result_date") for c in comparisons):
                return case_id, copy.deepcopy(row), copy.deepcopy(trace)
        self.fail("no priced proposed test with a result date is present in the scored traces")


if __name__ == "__main__":
    unittest.main()
