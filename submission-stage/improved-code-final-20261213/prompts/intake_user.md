## Request
- case_id: {{case_id}} (campaign {{campaign_id}})
- objective: {{objective}}
- qualifying outcome: {{success_event}}
- secondary metric: {{secondary_metric}} {{operator}} {{limit}} percent
- budget: {{budget}} USD · value per outcome: {{value}} · incentive per outcome: {{incentive}}
- evidence cutoff (as_of): {{as_of}} · decision deadline: {{deadline}}

### Question
{{question}}

## Client brief
{{brief}}

## Ad limits in force at the cutoff, with their notes
{{limits}}

## Placements (history resolved at the cutoff; eligible unless marked)
{{placements}}

## Completed comparisons
{{tests}}

## Deliveries or ads named in the question
{{named}}

Return ONE JSON object with exactly these keys. Every value must be copied
verbatim from the request, the signed notes or the placements above; when the
request does not state an item, use null (or an empty list / object).

{
  "family": "one of the allowed families",
  "goal_summary": "one sentence: what the client wants decided today",
  "rules": ["each explicit rule in the question that constrains the decision, in order"],
  "min_confirmed_outcomes": null,
  "per_ad_value": {},
  "shared_caps": [],
  "focus_ads": [],
  "focus_regions": [],
  "excluded_ads": [],
  "blocks": [],
  "fixed_options": [],
  "worst_case": null,
  "test_slot": null,
  "creative_checks": [],
  "crop": null,
  "conditional_followup": null,
  "peer_reference": null,
  "describe_ads": [],
  "asks": {}
}

Field notes (shapes contain placeholders, never values):
- min_confirmed_outcomes: N, only when the request requires at least N
  confirmed outcomes before funding an option.
- per_ad_value: {"<ad id>": <dollars>} only for ads with their own quoted
  contribution or value per outcome.
- shared_caps: [{"ads": ["<ad id>", "<ad id>"], "cap_usd": <dollars>,
  "effective_on": "<date>"}]; one entry per quoted date.
- focus_ads / focus_regions / excluded_ads: only for ads, markets or regions
  the request limits spending to, or says to defer or exclude.
- blocks: [{"ad_id": "<ad id>", "price": <dollars>}] for an indivisible
  reservation at a price quoted in the request or the signed note.
- fixed_options: [{"name": "<name>", "cost": <dollars>, "parts": [{"ad_id":
  "<ad id>", "region": "<region>", "spend": <dollars>, "outcomes": <count>,
  "installs": <count>, "uninstalls": <count>}]}] only when the request itself
  quotes fixed booking options with projected counts.
- worst_case: {"ad_id": "<ad id>", "cohort": <count>, "adjudicated":
  <count>, "unresolved": <count>, "misroutes": <count>} for a partially
  adjudicated audit with a best- and worst-case question.
- test_slot: {"media_per_arm_usd", "setup_fee_usd", "arms", "start_date",
  "required_per_arm", "assigned_per_arm_per_day", "review_days",
  "result_deadline"} with only the fields the request or signed note states.
- creative_checks: [{"ad_id": "<ad id>", "requirement": "exact wording the
  served creative must satisfy"}] for every ad whose eligibility depends on
  what viewers saw.
- crop: {"ads": ["<ad id>"], "top_percent": <percent>} when the request
  approves showing only the top part of an image.
- conditional_followup: {"ad_id": "<ad id>", "condition": "<stated
  condition>"} when a follow-up test is recommended only under a condition.
- peer_reference: {"delivery_id": "<delivery id>", "purpose": "benchmark"}
  when the request points at a past or peer report.
- describe_ads: ["<ad id>"] for creatives the request asks you to review or
  borrow an idea from.
- asks: booleans "comparison", "creative", "new_creative", "benchmark",
  "test_feasibility", "funnel_gap" (why an earlier count and the final result
  disagree). test_feasibility only when the request asks whether a test fits
  the remaining budget or a result date.
