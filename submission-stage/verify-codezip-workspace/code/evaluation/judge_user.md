## Request
- case: {{case_id}}
- objective: {{objective}}
- qualifying outcome: {{success_event}}
- secondary metric: {{secondary_metric}} {{operator}} {{limit}} percent
- budget: {{budget}} USD · evidence cutoff: {{as_of}}

### Question
{{question}}

## Placements of this case (history resolved at the cutoff by the tools)
{{placements}}

## Completed comparisons
{{tests}}

## The recommendation under review
Allocations: {{allocations}}
Unallocated budget: {{unallocated}} USD

Rationale:
{{rationale}}

Comparisons:
{{comparisons}}

Creative recommendations:
{{creative}}

## What to score
Score three things from 0 to 2 (2 = sound, 1 = weak or incomplete, 0 = wrong
or missing). Use only facts from the material above.

- evidence: the plan funds only placements with confirmed outcomes and a
  secondary metric inside the limit, leaves pending or failing placements
  unfunded, and nothing in the text relies on a pending, superseded or
  out-of-scope record.
- reasoning: the figures and claims in the text match the placement history;
  creative claims name a detail that was actually seen; a proposed test
  changes one element, holds the rest fixed and answers the client's
  question, including cost or timing when the question asks for them.
- decision: the plan follows the client's objective and every explicit
  instruction, respects the budget, the spend limits and the secondary limit,
  and explains what is left unallocated.

Return JSON:
{"evidence": 0, "reasoning": 0, "decision": 0,
 "note": "one or two sentences; name the placement, figure or instruction
 that caused a score below 2"}
