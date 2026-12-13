"""Cutoff-aware metric resolution: what is visible, what replaces what, and how limits are tested."""
from __future__ import annotations

import unittest

from tests.helpers import REQUIRES_DATASET, store
from tools import metrics as M


class TestDatesAndWords(unittest.TestCase):
    def test_fmt_date(self):
        self.assertEqual(M.fmt_date("2026-01-07"), "Jan 7")
        self.assertIsNone(M.fmt_date(None))

    def test_humanize_changes_whole_words_only(self):
        self.assertEqual(M.humanize("first_paid_delivered_eligible_app_order"), "first paid delivered eligible app order")
        self.assertEqual(M.humanize("unique_confirmed_ai_factory_guide_download"), "unique confirmed AI factory guide download")
        # "ai" and "us" are words of their own; they must not be patched inside other words
        self.assertEqual(M.humanize("gift_claim"), "gift claim")
        self.assertEqual(M.humanize("household_order"), "household order")

    def test_outcome_noun(self):
        self.assertEqual(M.outcome_noun(1, "first_fulfilled_attributed_app_order"), "first fulfilled attributed app order")
        self.assertEqual(M.outcome_noun(3, "first_fulfilled_attributed_app_order"), "first fulfilled attributed app orders")
        self.assertEqual(M.outcome_noun(2, "confirmed_eligible_gift_claim"), "confirmed eligible gift claims")
        self.assertEqual(M.outcome_noun(2, "four_distinct_lines_active_and_ports_complete"), "outcomes")
        self.assertEqual(M.outcome_noun(2, "retained_eligible_coastal_collection_order"), "retained eligible Coastal Collection orders")

    def test_meets_limit(self):
        self.assertTrue(M.meets_limit(9.17, "<=", 10))
        self.assertFalse(M.meets_limit(10.01, "<=", 10))
        self.assertTrue(M.meets_limit(95.0, ">=", 95))
        self.assertIsNone(M.meets_limit(None, "<=", 10))

    def test_ts(self):
        self.assertEqual(M.ts(0), "00:00")
        self.assertEqual(M.ts(3100), "00:03.1")
        self.assertEqual(M.ts(61000), "01:01")
        self.assertIsNone(M.ts(None))


class TestClassification(unittest.TestCase):
    def test_final_decoy_and_pending(self):
        self.assertEqual(M.classify_outcome({"measurement_definition": "final unique qualifying outcomes", "count": 3}), "final")
        self.assertEqual(M.classify_outcome({"measurement_definition": "operational dashboard export", "count": 90}), "decoy")
        self.assertEqual(M.classify_outcome({"measurement_definition": "pending review", "count": None}), "pending")
        self.assertEqual(M.classify_outcome({"measurement_definition": "qualifying order", "count": 5}), "plain")

    def test_resolve_outcome_cutoff_and_replacement(self):
        rows = [
            {"report_id": "r1", "event": "order", "stage": "outcome", "reported_on": "2026-03-01", "count": 10,
             "measurement_definition": "snapshot", "settles_on": None},
            {"report_id": "r2", "event": "order", "stage": "outcome", "reported_on": "2026-03-05", "count": 8,
             "measurement_definition": "signed review replacing snapshot", "settles_on": None},
            {"report_id": "r3", "event": "order", "stage": "outcome", "reported_on": "2026-03-09", "count": 99,
             "measurement_definition": "final", "settles_on": None},
        ]
        early = M.resolve_outcome(rows, "order", "2026-03-03")
        self.assertEqual((early["value"], early["report_id"]), (10, "r1"))
        later = M.resolve_outcome(rows, "order", "2026-03-06")
        # the signed review replaces the snapshot; the report published after the cutoff is invisible
        self.assertEqual((later["value"], later["report_id"]), (8, "r2"))
        self.assertEqual([s["report_id"] for s in later["superseded"]], ["r1"])

    def test_resolve_outcome_pending_and_decoy(self):
        rows = [{"report_id": "r1", "event": "order", "stage": "outcome", "reported_on": "2026-03-01", "count": None,
                 "measurement_definition": "review open", "settles_on": "2026-03-20"}]
        self.assertEqual(M.resolve_outcome(rows, "order", "2026-03-05")["status"], "pending")
        decoy = [{"report_id": "d", "event": "order", "stage": "outcome", "reported_on": "2026-03-01", "count": 500,
                  "measurement_definition": "planning deck", "settles_on": None}]
        self.assertEqual(M.resolve_outcome(decoy, "order", "2026-03-05")["status"], "unavailable")
        funnel = [{"report_id": "f", "event": "order", "stage": "funnel", "reported_on": "2026-03-01", "count": 500,
                   "measurement_definition": "scheduled", "settles_on": None}]
        self.assertEqual(M.resolve_outcome(funnel, "order", "2026-03-05")["status"], "unavailable")

    def test_resolve_secondary(self):
        rows = [{"report_id": "s1", "metric": "uninstall", "reported_on": "2026-03-01", "numerator": 3, "denominator": 30, "window_days": 7, "settles_on": None},
                {"report_id": "s2", "metric": "uninstall", "reported_on": "2026-04-01", "numerator": 9, "denominator": 30, "window_days": 7, "settles_on": None}]
        self.assertEqual(M.resolve_secondary(rows, "uninstall", "2026-03-15")["value"], 10.0)
        self.assertEqual(M.resolve_secondary(rows, "uninstall", "2026-04-15")["value"], 30.0)
        pending = [{"report_id": "p", "metric": "uninstall", "reported_on": "2026-03-01", "numerator": None, "denominator": 30, "window_days": 7, "settles_on": "2026-04-01"}]
        self.assertEqual(M.resolve_secondary(pending, "uninstall", "2026-03-15")["status"], "pending")

    def test_current_ad_limit_latest_effective_wins(self):
        rows = [{"limit_id": "l1", "effective_on": "2026-05-04", "reported_on": "2026-05-04", "max_spend_usd": 160},
                {"limit_id": "l2", "effective_on": "2026-05-06", "reported_on": "2026-05-06", "max_spend_usd": 120},
                {"limit_id": "l3", "effective_on": "2026-05-08", "reported_on": "2026-05-08", "max_spend_usd": 10}]
        current, superseded, future = M.current_ad_limit(rows, "2026-05-07")
        self.assertEqual(current["limit_id"], "l2")
        self.assertEqual([r["limit_id"] for r in superseded], ["l1"])
        self.assertEqual([r["limit_id"] for r in future], ["l3"])
        # a limit published after the cutoff is not in force, even when its effective date has passed
        late = [rows[0], {**rows[2], "reported_on": "2026-05-09"}]
        self.assertEqual(M.current_ad_limit(late, "2026-05-08")[0]["limit_id"], "l1")
        self.assertEqual(M.current_ad_limit(late, "2026-05-10")[0]["limit_id"], "l3")

    def test_pool_secondary(self):
        confirmed = [{"secondary": {"status": "confirmed", "numerator": 1, "denominator": 10, "window_days": 7, "settles_on": None}},
                     {"secondary": {"status": "confirmed", "numerator": 2, "denominator": 30, "window_days": 7, "settles_on": None}}]
        self.assertEqual(M.pool_secondary(confirmed)["value"], 7.5)
        mixed = confirmed[:1] + [{"secondary": {"status": "pending", "numerator": None, "denominator": 30, "window_days": 7, "settles_on": "2026-06-01"}}]
        self.assertEqual(M.pool_secondary(mixed)["status"], "pending")


@REQUIRES_DATASET
class TestOnThePublishedData(unittest.TestCase):
    """Every placement in every request resolves its reports at the cutoff, never after it."""

    @classmethod
    def setUpClass(cls):
        cls.packs = []

    def test_no_report_after_the_cutoff_is_used(self):
        from tools.evidence import build_pack
        st = store()
        dates = {r["report_id"]: r["reported_on"] for t in ("outcome_reports", "secondary_reports") for r in st.tables[t]}
        checked = 0
        for req in requests_all():
            pack = build_pack(st, req)
            for p in pack["placements"]:
                for r in p["deliveries"]:
                    for part in ("outcome", "secondary"):
                        rid = r[part]["report_id"]
                        if rid:
                            self.assertLessEqual(dates[rid], req["as_of"], f"{req['case_id']} {rid}")
                            checked += 1
                if p["ad_limit"]["current"]:
                    self.assertLessEqual(p["ad_limit"]["current"]["reported_on"], req["as_of"])
                    self.assertLessEqual(p["ad_limit"]["current"]["effective_on"], req["as_of"])
        self.assertGreater(checked, 1000)


def requests_all():
    from tests.helpers import requests
    return requests()


if __name__ == "__main__":
    unittest.main()
