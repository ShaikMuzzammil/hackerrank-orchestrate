# Submission status

Checked: 2026-12-13 (IST)

## Quick result

The supplied 500-case dataset passes the local output-contract evaluator. All 48 unit and regression tests pass when the dataset path is configured. This does not establish a HackerRank hidden-test score.

| Check | Result | Notes |
| --- | --- | --- |
| Unit and regression tests | PASS, 48/48 | Dataset configured; zero skipped |
| Worked examples | PASS, 37/37 | Allocation and metric examples |
| Submitted CSV | PASS, 500 rows | 500 unique case IDs; 8 columns |
| Deterministic evaluator | PASS, 500/500 | 0 notes, 0 failures |
| Code and transcript ZIP integrity | PASS | Includes 500 case traces |
| Gemini mocked transport tests | PASS, 2/2 | No network request |
| Live Gemini run | NOT RUN | Requires a newly rotated key |
| Official HackerRank judge / hidden tests | NOT VERIFIED | No official result available |
| Qualitative model judge | NOT RUN | Local evaluator used deterministic checks |

## Why the usage table can show zero

The final CSV was replayed offline from saved case traces. That replay made zero new model calls. Its saved traces show 493 tools-only cases and 7 model-backed cases. All seven have saved vision inspection and model text; zero cases are model-text-only.

The earlier saved run recorded 39 successful calls: 28 vision calls and 11 text calls. Those traces name GLM-4-Plus and GLM-5.3-Flash. They are not Gemini calls. The screenshot key was not used, and the saved CSV contains no Gemini-generated results.

## API key and next run

The key visible in the screenshot has been exposed. Revoke it in Google AI Studio and create a replacement. Do not send the replacement in chat or place it in files. Use the secure local prompt in code/GEMINI_SETUP.md.

Run the seven-case smoke test first. If it succeeds, run the full dataset with a new empty trace directory and a separate output CSV. Do not use resume with an old trace directory for a fresh model run: resume intentionally skips cases already present. The agent uses models only when the request needs model interpretation or visual review, so an enabled key does not mean 500 API calls.

Provider quota, rate limits, and billing may apply; there is no unlimited-use guarantee. Evaluate a fresh output and review its trace and usage reports before replacing the current submission.

## Upload files

The submission folder contains the three challenge artifacts: code.zip, output.csv, and chat_transcript.zip. STATUS.md is a verification note, not a fourth HackerRank upload slot. No upload was performed.
