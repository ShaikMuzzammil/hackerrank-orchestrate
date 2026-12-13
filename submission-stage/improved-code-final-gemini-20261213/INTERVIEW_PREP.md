# AI interview prep

Use this as a study guide. Explain the system in your own words and be ready to point to the code and traces. Do not claim a model, test, or score that is not recorded here.

## 45-second overview

This agent recommends how to allocate a fixed marketing budget across eligible ads and placements. It reads each request and its cutoff date, gathers the matching brief, delivery and outcome reports, secondary-metric reports, caps, comparisons, and creative assets. Python resolves the evidence that existed by the cutoff and computes the plan. A language model helps interpret unusual instructions, inspect a creative when visual compliance matters, and explain the result. Code validates the model's directive and explanation against the request and evidence. If the facts are missing or still pending, the plan leaves that spend unallocated. The output includes allocations, metrics, citations, comparisons, and a rationale; each case also has a trace.

## Walk through the architecture

1. **Read the request.** `main.py` loads one request at a time. `tools/store.py` reads its brief and the source data. The request date `as_of` is the evidence cutoff.
2. **Build the evidence pack.** `tools/evidence.py` joins eligible scopes to ads, delivery records, reports, limits, comparison data, and creative metadata. It also prepares source IDs that can be cited.
3. **Resolve historical metrics.** `tools/metrics.py` ignores reports after the cutoff, excludes dashboard and funnel decoys, uses a signed final report in place of the earlier snapshot it supersedes, and marks missing or unsettled evidence pending or unavailable. It pools counts and rates from the underlying numerator and denominator.
4. **Interpret constraints.** The analyst and request reader capture rules such as a named region, minimum evidence, quoted booking price, shared cap, creative requirement, or test deadline. Code grounds numbers in the request, brief, or signed note and cross-checks the directive.
5. **Inspect only when it can change the decision.** For served creative requirements, the vision step checks the available asset or sampled video frames. A `true` compliance verdict can make an option eligible; a failed or unknown verdict does not authorize spend.
6. **Plan with code.** `tools/planner.py` filters the candidates, ranks them for the stated objective, and applies the budget, placement scope caps, current ad limits, shared caps, request-specific rules, and secondary-metric limit. It computes the allocation and remaining budget; the model does not perform this arithmetic.
7. **Explain and validate.** The model can draft comparisons, recommendations, and rationale. Validators check IDs, citations, dates, prices, and numbers against the available evidence. Unsupported claims are repaired or replaced with a deterministic explanation.
8. **Write and evaluate.** `main.py` writes the required eight-column CSV and one JSON trace per case. The independent evaluator rebuilds the decision and checks the contract, constraints, citations, metrics, comparisons, and rationale.

## A concrete example

In `case_241`, the brief and signed placement note require the general engineering guide cover. Two ad variants have historical results, but the served asset for one shows the financial-services edition. That variant is excluded even though it has more confirmed downloads. The other compliant variant receives the available $140 budget. The row cites the placement instruction, outcome and secondary reports, ad records, and completed comparison. The decision is governed by the placement requirement and verified evidence, not by the highest raw outcome count.

## Why split deterministic and model work?

The model is useful for reading varied natural-language requests and visual media. Budget arithmetic, date cutoffs, metric calculations, hard constraints, and CSV serialization are easier to audit in ordinary code. This split limits the model's authority: it can suggest a directive or explanation, but it cannot create a qualifying outcome, change a cap, or spend through a failed constraint. When evidence or a creative check is incomplete, the planner fails closed and keeps the budget unallocated.

## Evaluation facts to state accurately

- The dataset has 500 scored requests across 30 client campaigns; the supplied worked set has 37 examples.
- The test suite ran **48 tests successfully**, including agreement with all 37 worked examples on allocations, unallocated budget, and metric values/statuses, plus mocked OpenAI-compatible Gemini text/image transport checks.
- The programmatic evaluator reviewed all **500/500** rows: **500 pass, 0 pass-with-notes, 0 fail**. These are local deterministic checks, not an official HackerRank score.
- The model judge was not run. This result does not establish the external qualitative score or leaderboard result.
- The saved model-backed traces record **39 successful calls and 118,543 tokens**, plus six rate-limited attempts with no token usage. They use labels `glm-4-plus` and `glm-5.3-flash`; GLM-5.4 was not used. Full billed cost is unknown because `glm-4-plus` has no exact rate match in the report.
- The final packaged CSV was emitted by `main.py --offline --resume` from saved per-case results. The corrected code restored mandatory citations from the evidence catalog before writing. This replay made no new model calls; the call totals above describe the saved model-backed results in the traces.

## Tradeoffs and limitations

- The standard planner ranks eligible placements and allocates in that order. Specialized code handles indivisible blocks and fixed-price slots. A more complex portfolio with interacting nonlinear returns could require a formal optimizer; this implementation does not claim a global optimum for every possible objective.
- The vision model sees the supplied image or sampled video frames, not every video frame or every real-world placement impression.
- Offline rules cover common request patterns, but an unusual natural-language constraint may need model interpretation. If a required creative check cannot be completed, that candidate stays unfunded; if the model service is down, unusual request rules may be missed and need review.
- The dataset is a historical snapshot. A production service would need freshness checks, access controls, drift and error monitoring, model-version tracking, and a human escalation path for high-impact or ambiguous decisions.
- Model-written prose can vary. The plan and metrics are computed by code; evaluation and saved traces make the decision inspectable.

## Likely questions

**How do you prevent future-data leakage?**  
Every evidence query is resolved against the request's `as_of` date. A later report is not visible to the metric resolver or citation pack. The evaluator checks that cited records existed by the cutoff.

**What happens when a result has not settled?**  
It is marked pending or unavailable, not treated as zero and not used to justify spend. The rationale can explain which report or settlement would change the decision.

**How do you compare creatives fairly?**  
Use the stored experiment arms and their dimensions. Credit one creative element only when the test varied that element while holding relevant conditions fixed; otherwise describe a whole-ad comparison. Judge the result against the client's primary metric and secondary limit.

**How do you handle a wrong or invented model number?**  
The directive is grounded against the literal request, brief, and signed notes. The evaluator recomputes arithmetic from source records. Unsupported citations or rationale numbers are rejected, repaired, or omitted.

**What is the main safety rule?**  
Unknown evidence cannot authorize spend. Eligibility, confirmed outcomes, the secondary limit, caps, and request constraints are enforced before the CSV is written.

**What would you improve next?**  
Run a fresh model-backed comparison on the visually dependent cases with a configured provider and evaluate the text with the optional model judge. Then add a broader adversarial request suite, measure per-family failures and latency, and add an optimizer only for request families where greedy ranking is not adequate. The submitted run did not use GLM-5.4 and did not include a model-judge score.

## Short demo sequence

1. Show one request's `as_of` date and explain which reports are visible at that time.
2. Open its trace and show the evidence pack, directive, exclusions, plan, and validator result.
3. Show the matching CSV row: allocation, remaining budget, metrics, comparison, evidence references, and rationale.
4. Open the case in `evaluation/evaluation.md` and explain what the local evaluator checked and what it cannot certify.
5. State one limitation and the next measurable experiment you would run.

## Terms in plain language

- **Primary metric:** the outcome the client wants to improve, such as cost per completed order.
- **Secondary limit:** a second result the client requires the plan to stay within, such as a return rate below a threshold.
- **Cutoff (`as_of`):** the last date whose evidence is allowed to influence the decision.
- **Fail closed:** if a required fact is unknown, do not spend as if it were proven.
- **Trace:** a per-request record of the evidence, decisions, model calls, validation, and final row.
