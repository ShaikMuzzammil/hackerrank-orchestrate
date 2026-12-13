# Improved Orchestrate solution

This folder contains the refreshed alternate solution and submission artifacts.

| File | Contents |
| --- | --- |
| `output.csv` | 500 scored requests, exact required header and case coverage |
| `code.zip` | Source, tests, evaluator reports, usage report, and all 500 per-case traces |
| `chat_transcript.zip` | Append-only development log and all 500 agent traces |
| `agent-trace.zip` | Standalone archive of all 500 per-case traces |
| `code/` | Editable source, regression suite, and reports |
| `code/MODEL_SETUP.md` | Optional secure environment setup for a GLM-5.4 run |
| `code/GEMINI_SETUP.md` | Secure Gemini setup, seven-case smoke run, and optional full-run commands |
| `code/INTERVIEW_PREP.md` | Architecture walkthrough, measured results, limitations, and interview practice |

Quick status checklist: see [STATUS.md](STATUS.md).

Verification performed on this bundle:

- 50/50 unit and regression tests passed, including all 37 worked examples, mocked Gemini text/image transport, and real-video frame extraction.
- Video sampling falls back to the pinned imageio-ffmpeg wheel when a system FFmpeg executable is absent; frame extraction passed on three supplied video assets.
- Deterministic evaluator: 500 pass, 0 notes, 0 fail. The model judge was not run.
- `output.csv` was emitted by `main.py --offline --resume` from 500 saved per-case results. The replay restored required citations through the code path and made no new model calls. All 500 output rows match their finalized traces.
- The saved model-backed results record 39 successful calls, 118,543 tokens, and 6 rate-limited attempts with no tokens. Recorded labels are `glm-4-plus` and `glm-5.3-flash`; GLM-5.4 was not used. Exact full-run cost is unavailable because there is no exact price match for `glm-4-plus`.
- The local programmatic evaluator and tests are not an official HackerRank score. The model judge and external qualitative evaluation were not run.
- Gemini OpenAI-compatible configuration is documented and covered with mocked no-network tests. No live Gemini request was made; rotate the key exposed in the screenshot before any live use.

For a new GLM-5.4 run, follow `code/MODEL_SETUP.md`. Keep the provided `dataset/` folder at the workspace root alongside this folder; the commands there use that layout.
