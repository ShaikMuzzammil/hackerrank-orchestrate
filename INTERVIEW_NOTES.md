# AI Interview Notes

## 60-second architecture pitch

The agent is a read-only evidence pipeline over the supplied CSV, briefs, SQLite reports, and local media. For each request it retrieves the campaign brief, eligible scopes, ad deliveries, settled outcomes, secondary reports, limits, comparisons, and creative metadata up to `as_of`. A deterministic planner ranks evidence-backed candidates, enforces shared scope caps and ad limits, and writes the required CSV. An optional LLM can improve rationale and test prose, but Python verifies every allocation and metric before serialization. An independent evaluator rereads the raw corpus and produces one verdict per case.

## Why “LLM proposes, code verifies”

Budget reconciliation, eligibility, cutoff handling, secondary operators, and metric arithmetic are safety-critical and reproducibility-sensitive. They are therefore computed in Python. A model is useful for explaining evidence, describing creative edits, and drafting controlled tests, but its prose is accepted only after the deterministic plan is already valid.

## Leakage and limits

Every report query filters `reported_on <= as_of` and chooses the latest visible snapshot. A null count with a future settlement date remains `pending`; it is never funded. Scope caps are shared across all ads in that scope. The latest visible ad-specific spend limit is applied in addition to the scope cap. Funding requires confirmed primary evidence and a confirmed secondary rate satisfying the request operator.

## Comparisons and creative evidence

Completed comparisons are retrieved from `ab_tests.sqlite` only when reported by the cutoff. Proposed tests state the varied element, held-fixed audience/placement/offer/CTA, and a switch rule using both primary and secondary metrics. Creative recommendations use catalog copy, CTA, local media metadata, and supplied timestamped video-segment metrics; the corresponding source IDs are emitted in `evidence_refs_json`.

## Evaluator and failure handling

The evaluator independently rereads the SQLite corpus. It checks exact row/case coverage, JSON arrays, evidence-backed ad/scope pairs, settled evidence, secondary-limit compliance, per-ad and shared-scope caps, budget reconciliation, rationale, and valid source references. A malformed plan fails verification and is not written as a valid row. The full offline run produced 500 rows and 500 trace records; evaluator result: PASS 500, WARN 0, FAIL 0.

## Cost and limitations

The submitted run used the offline deterministic path: 500 requests, 0 model calls, 0 input/output model tokens, estimated total cost $0, estimated cost per request $0. The trade-off is that media interpretation uses the supplied metadata and segment metrics rather than a paid VLM. The optional provider path should be tested on eight requests before any paid full run.

## Ten likely interview questions

1. **Why not let the model allocate directly?** Because caps, cutoffs, and protected metrics must be auditable and deterministic.
2. **How did you prevent future leakage?** Every report selection filters on `reported_on <= as_of`; future settlement rows are not visible.
3. **What happens to pending outcomes?** They are labeled pending, cited when relevant, and excluded from current funding.
4. **How are secondary rates calculated?** Numerators and denominators are pooled across visible delivery cohorts, then compared using the request’s operator and limit.
5. **How are scope caps enforced?** A scope cap is tracked across every selected ad in that scope, not independently per ad.
6. **How are ad limits handled?** The latest ad-specific limit effective and reported by the cutoff is applied in addition to the scope cap.
7. **How do you use comparisons?** Completed tests support claims only when available by cutoff; otherwise the agent proposes arms, fixed factors, and a two-metric decision rule.
8. **What does the evaluator test?** Evidence retrieval, cutoff status, eligibility, caps, secondary limits, budget math, schema, and citations.
9. **What did the final run cost?** Nothing: the final reproducible run used no external model and cost $0.
10. **What would you improve next?** Add an optional VLM for richer image/video descriptions, compare it against the current segment-metric path on a small sample, and keep deterministic verification unchanged.
