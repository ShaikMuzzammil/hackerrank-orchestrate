# Campaign planner solution

This solution treats the local corpus as a read-only evidence store. For every request it retrieves the brief, eligible scopes, ad catalog, delivery rows, outcome reports, secondary reports, ad limits, completed comparisons, and local media metadata. It applies the request's `as_of` cutoff before selecting the latest report, marks unsettled rows as pending, computes weighted secondary rates, and lets only settled candidates that pass the requested limit receive budget.

The planner is intentionally hybrid. Python performs eligibility, cutoff, caps, metric math, allocation, CSV serialization, and verification. If `--llm` is supplied with `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`, a model may improve evidence-grounded rationale and test prose; it cannot change allocations or decision metrics. With no key, the reproducible offline planner still generates a complete submission.

## Setup

From the repository root on Windows:

```powershell
py -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r code\requirements.txt
```

The requirements file is intentionally standard-library only. `ffmpeg` is optional because the challenge supplies video segment metrics; the planner still reads and validates referenced local media files.

## Run and verify

```powershell
py code\tests\test_pipeline.py
py code\main.py --sample
py code\evaluation\main.py --sample
py code\main.py --workers 6
py code\evaluation\main.py
```

The sample run writes the 37-row `output.csv`, `code/traces/sample_agent_traces.jsonl`, and `code/evaluation/usage_report.md`. The full run writes 500 rows and `code/traces/scored_agent_traces.jsonl`. Output JSON cells are compact arrays, the CSV uses UTF-8/LF, and no output row is hand-edited.

Optional model refinement:

```powershell
$env:OPENAI_API_KEY = "..."
$env:MODEL = "gpt-4o-mini"
py code\main.py --sample --limit 8 --llm
```

Never commit or package the key. Provider usage and estimated cost are written to `evaluation/usage_report.md`; the offline path reports zero calls and zero cost.

## Evaluator

`evaluation/main.py` independently rereads the SQLite corpus. It checks the exact input case set, JSON arrays, budget reconciliation, eligible evidence-backed scope/ad pairs, settled primary and secondary evidence, current caps, the requested secondary operator, rationale, and source IDs. Seeded-fault tests cover pending evidence, secondary-limit violations, and budget mismatch. A scored case receives one PASS or FAIL verdict in `evaluation/evaluation.md`.

## Known limitations

The corpus contains precomputed video-segment metrics but no OCR/VLM dependency is required. Media recommendations therefore use the catalog copy, file metadata, and supplied timestamp metrics. The optional LLM endpoint is not required for reproducibility and should be evaluated on a small sample before any full paid run.
