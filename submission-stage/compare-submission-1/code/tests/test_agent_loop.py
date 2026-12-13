"""The agent loop with a scripted model: what the models must deliver for a case to be answered.

The model is replaced by a script, so these tests run without a model service and check the loop
itself: the short strategist answer for a plain request, the repair when a requested test is
missing, and the replacement of a decision rule that states no condition.
"""
from __future__ import annotations

import json
import unittest

from tests.helpers import REQUIRES_DATASET, requests, store


class ScriptedModel:
    """Returns the given objects in order and remembers every call."""

    def __init__(self, replies):
        from agent.llm import Usage
        self.replies = list(replies)
        self.tags = []
        self.usage = Usage()

    def chat_json(self, system, user, tag="json", images=()):
        self.tags.append(tag)
        self.usage.add(tag=tag, model="scripted", usage={"total_tokens": 100}, latency_s=0.0, cached=False, ts=0)
        reply = self.replies.pop(0) if self.replies else {}
        return reply, json.dumps(reply)

    def chat(self, system, user, tag="chat", images=()):
        return json.dumps(self.chat_json(system, user, tag=tag, images=images)[0])


def pick(predicate):
    """The first scored request whose merged directive satisfies the predicate (no creative to inspect)."""
    from agent import analyst, reader
    from tools.evidence import build_pack
    st = store()
    for req in requests():
        pack = build_pack(st, req)
        directive = analyst.cross_check(analyst.fallback_directive(pack, st), st, pack)
        directive = reader.merge(directive, reader.read_request(st, pack))[0]
        if not analyst.needs_creative_check(directive, pack) and predicate(directive):
            return req
    raise AssertionError("no fitting request in the dataset")


@REQUIRES_DATASET
class TestAgentLoop(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.st = store()
        cls.plain = pick(lambda d: not analyst_needs_full(d))
        cls.with_test = pick(lambda d: analyst_needs_full(d) and (d.get("asks") or {}).get("test")
                             and not d.get("conditional_followup"))

    def solve(self, req, replies):
        from agent.orchestrator import run_case
        model = ScriptedModel([{"family": "standard"}] + replies)
        return model, run_case(self.st, req, llm=model, trace_dir=None, mode="llm")

    def test_plain_request_gets_the_short_strategist_answer_and_tool_chosen_citations(self):
        model, (row, trace) = self.solve(self.plain, [{"rationale": "Fund the placement with confirmed history.",
                                                      "what_would_change_plan": "A signed report for the pending placement."}])
        self.assertEqual(model.tags, ["intake", "explain"])
        self.assertTrue(row["rationale"].startswith("Fund the placement with confirmed history."))
        self.assertEqual(trace["model_use"]["calls"], 2)
        self.assertEqual(trace["model_use"], {**trace["model_use"], "interpret": True, "vision": False, "explain": True})
        cited = {e["source_id"] for e in json.loads(row["evidence_refs_json"])}
        self.assertIn(self.plain["case_id"], cited)
        for a in json.loads(row["allocations_json"]):
            self.assertIn(a["scope"]["scope_id"], cited)
        self.assertEqual(json.loads(row["comparisons_json"]), [])
        self.assertEqual(json.loads(row["creative_recommendations_json"]), [])

    def test_missing_proposed_test_is_asked_again(self):
        proposed = {"status": "proposed", "comparison_id": None, "arms": ["A: ad_1 as approved", "B: ad_1 with a shorter opening"],
                    "varied": ["the length of the opening scene"], "held_fixed": ["audience", "placement", "offer"]}
        model, (row, trace) = self.solve(self.with_test, [
            {"evidence": [], "comparisons": [], "creative_recommendations": [], "rationale": "The rollout is funded."},
            {"evidence": [], "comparisons": [proposed], "creative_recommendations": [], "rationale": "The rollout is funded."},
        ])
        self.assertEqual(model.tags[:3], ["intake", "explain", "explain:repair"])
        statuses = [c["status"] for c in json.loads(row["comparisons_json"])]
        self.assertIn("proposed", statuses)

    def test_decision_rule_without_a_condition_is_replaced_by_the_computed_rule(self):
        weak = {"status": "proposed", "comparison_id": None, "arms": ["A: ad_1 as approved", "B: ad_1 with a shorter opening"],
                "varied": ["the length of the opening scene"], "held_fixed": ["audience", "placement", "offer"],
                "decision_rule": "cost per outcome and the secondary rate"}
        model, (row, trace) = self.solve(self.with_test, [
            {"evidence": [], "comparisons": [weak], "creative_recommendations": [], "rationale": "The rollout is funded."},
        ])
        rule = next(c["decision_rule"] for c in json.loads(row["comparisons_json"]) if c["status"] == "proposed")
        self.assertIn("only if", rule)


def analyst_needs_full(directive):
    from agent import analyst
    return analyst.needs_full_draft(directive)


if __name__ == "__main__":
    unittest.main()
