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

Return ONE JSON object with exactly these keys:

{
  "rationale": "3 to 6 sentences",
  "what_would_change_plan": "one sentence or null"
}

- rationale: how the plan fits the client's goal, budget and secondary limit; why each placement
  left out is not funded; answer every explicit question of the request. Use only numbers from
  this material. The citations are chosen by the agent's tools from the records behind these
  figures.
- what_would_change_plan: the evidence that would change today's decision.
