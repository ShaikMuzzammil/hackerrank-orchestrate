# Gemini API setup (PowerShell)

## Rotate the exposed key first

The key shown in the shared screenshot is exposed. Revoke it in [Google AI Studio API keys](https://aistudio.google.com/apikey) and create a replacement. Do not paste the replacement into chat, source files, `.env`, logs, or ZIPs.

This agent already supports OpenAI-compatible chat and image requests. Google's documented compatibility endpoint is `https://generativelanguage.googleapis.com/v1beta/openai/`; it uses `Authorization: Bearer ...` and supports `image_url` data URLs. This setup selects `gemini-4-hydrogen`, which supports text and image inputs. See Google's [OpenAI compatibility guide](https://ai.google.dev/gemini-api/docs/openai) and [model list](https://ai.google.dev/gemini-api/docs/models).

## Install video support

From the repository root in PowerShell, install the pinned runtime requirement before running:
./.venv/Scripts/python.exe -m pip install -r ./improved-solution/code/requirements.txt

The imageio-ffmpeg wheel provides a bundled FFmpeg executable when the machine has no system FFmpeg. If frame extraction still fails, the agent marks visual compliance unverified instead of asking a text-only model to guess.

## Seven-case smoke run

Open PowerShell at the repository root. The key is read without echo and stays in the current process environment; it is never written to the project. The run below uses a fresh trace directory and writes a separate smoke CSV. API quota or billing may apply; check the Google AI Studio usage page for your account.

```powershell
$Repo = 'C:\Users\shaik\Downloads\hackerrank-orchestrate-december26-main2\hackerrank-orchestrate-december26-main'
Set-Location -LiteralPath $Repo
$Py = (Resolve-Path .\.venv\Scripts\python.exe).Path

$secureGeminiKey = Read-Host 'Enter the NEW rotated Gemini API key' -AsSecureString
$env:LLM_API_KEY = (New-Object System.Net.NetworkCredential('', $secureGeminiKey)).Password
Remove-Variable secureGeminiKey
$env:ORCHESTRATE_LLM_BACKEND = 'openai'
$env:LLM_BASE_URL = 'https://generativelanguage.googleapis.com/v1beta/openai'
$env:LLM_MODEL = 'gemini-4-hydrogen'

try {
    Push-Location .\improved-solution\code
    & $Py main.py --dataset ..\..\dataset --requests ..\..\dataset\marketing_requests.csv `
      --out ..\gemini-smoke.csv `
      --cases case_126,case_127,case_241,case_391,case_435,case_579,case_588 `
      --workers 1 --traces traces-gemini-smoke --usage-dir traces-gemini-smoke\usage
    $RunExit = $LASTEXITCODE
    Pop-Location
    if ($RunExit -ne 0) { throw "Gemini smoke run failed with exit code $RunExit" }
} finally {
    Remove-Item Env:LLM_API_KEY,Env:ORCHESTRATE_LLM_BACKEND,Env:LLM_BASE_URL,Env:LLM_MODEL -ErrorAction SilentlyContinue
}
```

Inspect `improved-solution\gemini-smoke.csv` and its seven traces. This is a smoke output, not the complete submission CSV.

## Optional complete run

If the smoke run succeeds and you choose to spend the account's quota on a fresh full run, repeat the secure-key setup above, then run from the repository root:

```powershell
Push-Location .\improved-solution\code
& $Py main.py --dataset ..\..\dataset --requests ..\..\dataset\marketing_requests.csv `
  --out ..\gemini-output.csv --workers 1 --traces traces-gemini `
  --usage-dir traces-gemini\usage --tokens-per-minute 6000
if ($LASTEXITCODE -ne 0) { throw 'Gemini full run failed' }

& $Py evaluation\main.py --dataset ..\..\dataset --requests ..\..\dataset\marketing_requests.csv `
  --output ..\gemini-output.csv --traces traces-gemini --judge none `
  --report evaluation\gemini-evaluation.md
if ($LASTEXITCODE -ne 0) { throw 'Gemini evaluation failed' }

& $Py evaluation\usage_report.py --usage 'traces-gemini\usage\*.jsonl' --requests 500 `
  --report evaluation\gemini-usage.md
Pop-Location
```

Use the output only after reviewing all three generated reports/artifacts. Rebuild the submission ZIPs from the new output, matching traces, usage report, and transcript; do not combine the smoke CSV with the current 500-case traces. Clear the environment variables after the run as shown in the smoke command.

## No-network coverage

`tests/test_llm_openai_backend.py` checks the Gemini-compatible URL, Bearer header, model setting, and image payload using mocked HTTP responses. It does not contact Google or validate the rotated key. A live run requires that new key and account access.
