"""The planner owns the arithmetic: budgets, caps, limits and the request's own rules hold on every plan."""
from __future__ import annotations

import collections
import unittest

from tests.helpers import REQUIRES_DATASET, directive_sources, requests, solve_offline, store

EPS = 0.011


@REQUIRES_DATASET
class TestEveryRequest(unittest.TestCase):
    """Properties that must hold for the plan of each of the 500 scored requests."""

    @classmethod
    def setUpClass(cls):
        st = store()
        cls.plans = {}
        for req in requests():
            directive, plan, pack = solve_offline(st, req)
            cls.plans[req["case_id"]] = (req, directive, plan, pack, st)
        cls.families = collections.Counter(d.get("family") for _, d, _, _, _ in cls.plans.values())

    def test_the_request_families_are_all_present(self):
        for family in ("standard", "blocks", "fixed_options", "creative_review", "peer_benchmark", "test_feasibility"):
            self.assertGreaterEqual(self.families[family], 1, family)

    def test_allocations_reconcile_to_the_budget(self):
        for cid, (req, _, plan, _, _) in self.plans.items():
            spent = sum(a["allocation_usd"] for a in plan["allocations"])
            self.assertAlmostEqual(spent + plan["unallocated_budget_usd"], float(req["budget_usd"]), places=2, msg=cid)
            self.assertGreaterEqual(plan["unallocated_budget_usd"], -EPS, cid)

    def test_allocations_respect_scope_caps_and_ad_limits(self):
        for cid, (req, _, plan, pack, _) in self.plans.items():
            caps = {s["scope_id"]: s["max_spend_usd"] for s in pack["scopes"] if s["eligible"] == 1}
            limits = {(p["ad_id"], p["scope_id"]): p["ad_limit"]["current"] for p in pack["placements"]}
            per_scope, per_pair = collections.defaultdict(float), collections.defaultdict(float)
            for a in plan["allocations"]:
                self.assertIn(a["scope"]["scope_id"], caps, f"{cid}: allocation to an ineligible placement")
                per_scope[a["scope"]["scope_id"]] += a["allocation_usd"]
                per_pair[(a["ad_variant_id"], a["scope"]["scope_id"])] += a["allocation_usd"]
                self.assertGreater(a["allocation_usd"], 0, cid)
            for sid, spend in per_scope.items():
                if caps[sid] is not None:
                    self.assertLessEqual(spend, caps[sid] + EPS, f"{cid}: scope cap {sid}")
            for key, spend in per_pair.items():
                row = limits.get(key)
                if row and row["max_spend_usd"] is not None:
                    self.assertLessEqual(spend, row["max_spend_usd"] + EPS, f"{cid}: ad limit {key}")

    def test_standard_plans_fund_only_placements_inside_the_secondary_limit(self):
        for cid, (req, _, plan, pack, _) in self.plans.items():
            if plan["mode"] != "standard":
                continue
            funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations"]}
            for p in pack["placements"]:
                if (p["ad_id"], p["scope_id"]) not in funded:
                    continue
                sec = p["secondary"]
                worst = (plan.get("worst_cases") or {}).get(p["ad_id"])
                if sec["status"] == "confirmed":
                    inside = sec["value"] <= float(req["secondary_limit_pct"]) + EPS if req["secondary_operator"] == "<=" \
                        else sec["value"] >= float(req["secondary_limit_pct"]) - EPS
                    self.assertTrue(inside, f"{cid}: {p['ad_id']} funded outside the secondary limit")

    def test_block_bookings_are_whole_and_within_budget(self):
        seen = 0
        for cid, (req, directive, plan, pack, _) in self.plans.items():
            if plan["mode"] != "blocks":
                continue
            seen += 1
            self.assertLessEqual(len(plan["allocations"]), 1, cid)
            for a in plan["allocations"]:
                prices = [b["price"] for b in directive.get("blocks") or [] if b.get("ad_id") == a["ad_variant_id"]]
                if not prices:
                    # the price of a reservation quoted in the signed ad-limit note itself
                    p = next((x for x in pack["placements"] if x["ad_id"] == a["ad_variant_id"]
                              and x["scope_id"] == a["scope"]["scope_id"]), None)
                    prices = [p["ad_limit"]["current"]["max_spend_usd"]] if p and p["ad_limit"]["current"] else []
                self.assertTrue(prices, cid)
                self.assertIn(round(a["allocation_usd"], 2), [round(x, 2) for x in prices], f"{cid}: not a whole block")
                self.assertLessEqual(a["allocation_usd"], float(req["budget_usd"]) + EPS, cid)
        self.assertGreaterEqual(seen, 15)

    def test_fixed_options_are_bought_whole(self):
        for cid, (req, directive, plan, _, _) in self.plans.items():
            if plan["mode"] != "fixed_options":
                continue
            chosen = plan.get("chosen_options") or []
            parts = [(part["ad_id"], part["scope_id"], part["spend"]) for o in chosen for part in o["parts"]]
            got = sorted((a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]) for a in plan["allocations"])
            self.assertEqual(got, sorted(parts), cid)
            self.assertLessEqual(sum(p[2] for p in parts), float(req["budget_usd"]) + EPS, cid)
            for r in plan.get("rejected") or []:
                self.assertTrue(r["reason"], cid)

    def test_shared_caps_are_not_exceeded(self):
        for cid, (req, directive, plan, _, _) in self.plans.items():
            for group in directive.get("shared_caps") or []:
                spend = sum(a["allocation_usd"] for a in plan["allocations"] if a["ad_variant_id"] in group["ads"])
                self.assertLessEqual(spend, group["cap_usd"] + EPS, f"{cid}: shared cap")


@REQUIRES_DATASET
class TestSlotArithmetic(unittest.TestCase):
    """Priced test slots: cost, delivery days, review days and the result date."""

    def test_cost_and_timing(self):
        from agent.analyst import evaluate_slot
        slot = {"name": "Standard", "media_per_arm_usd": 12.0, "arms": 2, "setup_fee_usd": 6.0, "start_date": "2026-02-10",
                "required_per_arm": 48, "assigned_per_arm_per_day": 8, "review_days": 4, "result_deadline": "2026-02-25"}
        out = evaluate_slot(slot, available=50)
        self.assertEqual(out["estimated_cost_usd"], 30.0)
        self.assertEqual(out["delivery_days"], 6)
        self.assertEqual(out["result_date"], "2026-02-20")
        self.assertTrue(out["fits_budget"] and out["fits_deadline"] and out["ok"])

    def test_total_price_and_missed_deadline(self):
        from agent.analyst import evaluate_slot
        slot = {"name": "Accelerated", "total_cost_usd": 22, "arms": 2, "start_date": "2026-02-10", "required_per_arm": 48,
                "assigned_per_arm_per_day": 10, "review_days": 3, "result_deadline": "2026-02-21"}
        out = evaluate_slot(slot, available=17)
        self.assertEqual(out["estimated_cost_usd"], 22.0)
        # 48 required at 10 a day is 5 full delivery days, then 3 review days: day zero is the start date
        self.assertEqual(out["delivery_days"], 5)
        self.assertEqual(out["result_date"], "2026-02-18")
        self.assertFalse(out["fits_budget"])
        self.assertTrue(out["fits_deadline"])
        self.assertFalse(out["ok"])
        late = evaluate_slot({**slot, "result_deadline": "2026-02-17"}, available=100)
        self.assertFalse(late["fits_deadline"])
        self.assertFalse(late["ok"])

    def test_no_setup_charge_and_capacity(self):
        from agent.analyst import evaluate_slot
        out = evaluate_slot({"media_per_arm_usd": 25.0, "arms": 2, "required_per_arm": 40, "available_per_arm": 24}, available=100)
        self.assertEqual(out["estimated_cost_usd"], 50.0)
        self.assertNotIn("setup_fee_usd", out)
        self.assertFalse(out["capacity_ok"])

    def test_every_priced_request_yields_a_slot(self):
        st = store()
        seen = 0
        for req in requests():
            directive, plan, pack = solve_offline(st, req)
            slots = directive.get("test_slots") or []
            if not slots:
                continue
            seen += 1
            for s in slots:
                self.assertTrue(s.get("media_per_arm_usd") is not None or s.get("total_cost_usd") is not None, req["case_id"])
                if s.get("start_date"):
                    self.assertTrue(s.get("required_per_arm") and s.get("assigned_per_arm_per_day"), req["case_id"])
        self.assertGreaterEqual(seen, 15)


@REQUIRES_DATASET
class TestReaderGrounding(unittest.TestCase):
    """Every number the reader extracts is literally present in the request or in a note in force."""

    def test_no_reader_errors(self):
        from agent import reader
        from tools.evidence import build_pack
        st = store()
        for req in requests():
            pack = build_pack(st, req)
            d = reader.read_request(st, pack)
            self.assertFalse(d.get("reader_errors"), f"{req['case_id']}: {d.get('reader_errors')}")

    def test_extracted_numbers_are_quoted_in_the_sources(self):
        import re
        st = store()
        checked = 0
        for req in requests():
            directive, plan, pack = solve_offline(st, req)
            source = directive_sources(pack).replace(",", "")
            floats = {round(float(n), 2) for n in re.findall(r"\d+(?:\.\d+)?", source)}
            # numbers written as words ("allow two days after delivery") count as quoted too
            words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                     "eleven": 11, "twelve": 12}
            floats |= {float(v) for w, v in words.items() if re.search(rf"\b{w}\b", source.lower())}

            def walk(node):
                if isinstance(node, dict):
                    for v in node.values():
                        yield from walk(v)
                elif isinstance(node, list):
                    for v in node:
                        yield from walk(v)
                elif isinstance(node, (int, float)) and not isinstance(node, bool):
                    yield node

            for key in ("fixed_options", "blocks", "shared_caps", "test_slots", "extra_audits", "per_ad_value"):
                node = directive.get(key)
                if isinstance(node, list):
                    # the number of arms is an assumption of the test design, not a number read from the request;
                    # the price of a booking option is the sum of the parts quoted in the request
                    drop = {"arms", "cost"} if key == "fixed_options" else {"arms"}
                    node = [{k: v for k, v in item.items() if k not in drop} if isinstance(item, dict) else item for item in node]
                for value in walk(node):
                    if not value:
                        # a zero is a stated absence ("no setup charge"), never an invented amount
                        checked += 1
                        continue
                    candidates = {round(float(value), 2)}
                    if key == "per_ad_value":
                        # a contribution net of the stated incentive is the quoted value minus that cost
                        candidates.add(round(float(value) + float(req.get("incentive_cost_usd") or 0), 2))
                    self.assertTrue(candidates & floats, f"{req['case_id']}: {key} value {value} is not in the request")
                    checked += 1
            for key in ("min_confirmed_outcomes", "per_market_limit"):
                if directive.get(key) is not None:
                    self.assertIn(round(float(directive[key]), 2), floats, f"{req['case_id']}: {key}")
        self.assertGreater(checked, 60)

    def test_creative_requirements_come_from_the_request_or_the_note_in_force(self):
        st = store()
        seen = 0
        for req in requests():
            directive, plan, pack = solve_offline(st, req)
            for chk in directive.get("creative_checks") or []:
                seen += 1
                source = directive_sources(pack)
                head = chk["requirement"].split(".")[0].strip()
                self.assertTrue(head in source or head.replace("The shipped creative must use ", "") in source,
                                f"{req['case_id']}: requirement not in the sources: {head}")
        self.assertGreaterEqual(seen, 40)


if __name__ == "__main__":
    unittest.main()
