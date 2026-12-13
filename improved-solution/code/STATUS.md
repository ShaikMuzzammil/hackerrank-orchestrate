# Submission status

Checked: 2026-12-13 (IST)

## Quick result

The supplied 500-case dataset passes the local output-contract evaluator. All 50 unit and regression tests pass with the dataset configured. This is not an official HackerRank hidden-test result.

| Check | Result | Notes |
| --- | --- | --- |
| Unit and regression tests | PASS, 50/50 | Dataset configured; zero skipped |
| Worked examples | PASS, 37/37 | Allocation and metric examples |
| Submitted CSV | PASS, 500 rows | 500 unique case IDs; 8 columns |
| Deterministic evaluator | PASS, 500/500 | 0 notes, 0 failures |
| Video frame extraction | PASS | Bundled fallback extracted frames from all 3 supplied test videos |
| Code and transcript ZIP integrity | PASS | Includes 500 case traces |
| Gemini mocked text/image tests | PASS, 2/2 | No network request |
| Live Gemini run | NOT RUN | Requires a newly rotated key |
| Official HackerRank judge / hidden tests | NOT VERIFIED | No official result available |
| Qualitative model judge | NOT RUN | Local evaluator used deterministic checks |

## Model coverage

The final CSV was replayed offline from saved case traces. That replay made zero new model calls. The saved traces show 493 tools-only cases and 7 model-backed cases. All seven include saved vision inspection and model text; zero cases are model-text-only.

The earlier saved run recorded 39 successful calls: 28 vision calls and 11 text calls. Those traces name GLM-4-Plus and GLM-5.3-Flash. They are not Gemini calls. Gemini live calls remain zero, and the current CSV contains no Gemini-generated results.

## API key and run instructions

The key visible in the screenshot has been exposed. Revoke it in Google AI Studio and create a replacement. Never paste the replacement in chat or save it in project files. Use the secure local prompt in code/GEMINI_SETUP.md.

Install the pinned requirements first; imageio-ffmpeg supplies a portable FFmpeg executable when a system FFmpeg is not installed. Run the seven-case Gemini smoke test first. For a fresh full run, use a new empty trace directory and separate CSV. Do not use resume with old traces: resume intentionally skips cases already present.

The agent uses models when a request needs language interpretation or visual review; enabling an API key does not mean every request should make a model call. Provider quotas and billing may apply. No unlimited-use guarantee exists.

## Upload files

The submission folder contains the three challenge artifacts: code.zip, output.csv, and chat_transcript.zip. STATUS.md is a verification note, not a fourth upload slot. No upload was performed.
