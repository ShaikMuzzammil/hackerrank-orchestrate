## Request
{{question}}

Directive from the request analyst:
- family: {{family}}
- goal: {{goal}}
- rules: {{rules}}

## Plan computed by the tools (fixed; explain, do not change)
Allocations: {{allocations}}
Unallocated budget: {{unallocated}} USD
Candidate notes:
{{candidates}}

## Metrics per ad and placement (already in the output; for your reference)
{{metrics}}

## Completed comparisons, resolved from the reports
{{tests}}

## Creative inspection by the vision model
{{creative}}

## Test and booking arithmetic computed by the tools
{{feasibility}}

## Answers to the request's other questions, computed by the tools
{{answers}}

## Citation catalog (source_id: detail)
{{catalog}}

Return ONE JSON object with exactly these keys:

{
  "evidence": [{"source_id": "...", "detail": "..."}],
  "comparisons": [],
  "creative_recommendations": [],
  "rationale": "3 to 6 sentences",
  "what_would_change_plan": "one sentence or null"
}

- evidence: the records that support this plan, most important first. Always
  include the case id, the scope of every funded placement, the outcome and
  secondary reports behind every funded placement and every placement left out
  for failing or pending evidence, and any ad limit that bounds an allocation.
  Leave out records that do not bear on the decision.
- comparisons: for a completed comparison that matters to the decision, copy
  the analyzed entry (keep its comparison_id, arms and numbers; you may
  sharpen `varied` and `held_fixed` using the creative inspection; when the
  record only says the presentation changed, name what the inspection shows
  differs between the two arms). When the request asks to propose or recommend
  a test, `comparisons` must contain exactly one proposed entry. Its single
  varied element is one concrete change taken from the creative inspection
  (a named scene, line of copy, length, image or setting), never a category
  such as "creative" or "rollout-ready creative"; name the change in the
  second arm. Otherwise add a proposed entry only when more evidence would
  change the plan:
  {"status": "proposed", "comparison_id": null, "arms": ["A: ad_208 as approved",
  "B: ad_208 with the first scene shortened"], "varied": ["the single element that changes"],
  "held_fixed": ["audience", "placement", "offer", "copy", "spend per arm"],
  "decision_rule": "the result on the primary and secondary metric that would
  make the client switch"}.
  If the request prices the test, add "estimated_cost_usd",
  "available_for_test_usd" and "fits_budget" from the arithmetic above, and
  "fits_deadline" only when the request gives a deadline for the result.
- creative_recommendations: only when the request asks what to keep, edit,
  test or create, or when a creative detail decides what may run:
  {"ad_variant_id": "ad_13 or null for a new creative", "element": "video
  opening | primary copy | image | ...", "proposed_change": "what to do",
  "reference": "timestamp, image detail or line of copy", "reason": "why",
  "source_id": "catalog id that shows the detail"}.
- rationale: how the plan fits the client's goal, budget and secondary limit;
  why each excluded or pending placement is not funded; answer every explicit
  question of the request (benchmark usability, what may go live, what the
  completed test isolated, booked counts, test cost and timing). Use only
  numbers from this material. Do not say that a test is paid from the
  remaining balance unless the request prices the test. When the request asks
  what one more failure would do, how much room a rate has, or what a pending
  candidate would cost, use the computed answers above as written.
- what_would_change_plan: the evidence that would change today's decision.
