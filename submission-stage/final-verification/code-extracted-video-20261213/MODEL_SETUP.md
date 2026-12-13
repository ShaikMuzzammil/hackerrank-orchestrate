# Optional GLM-5.4 setup

The submitted 500-row output was generated with the recorded Z.ai CLI model labels `glm-4-plus` and `glm-5.3-flash`; GLM-5.4 was not used for that run. The run traces contain 39 successful model calls and 118,543 tokens across seven model-dependent requests. The deterministic planner and evaluator run without model credentials.

To use GLM-5.4 through Z.ai's OpenAI-compatible API, set these variables in the PowerShell session that will run the agent. The API key is entered without echoing and is not written to the repository:

The commands below assume `code.zip` has been extracted into a folder named `code` beside the supplied `dataset/` folder, and PowerShell is currently in `code/`. In this development checkout, the source folder is nested one level deeper, so use `..\..\dataset` in place of `..\dataset`.

```powershell
$secureKey = Read-Host "Z.AI API key" -AsSecureString
$env:LLM_API_KEY = (New-Object System.Net.NetworkCredential('', $secureKey)).Password
Remove-Variable secureKey
$env:ORCHESTRATE_LLM_BACKEND = "openai"
$env:LLM_BASE_URL = "https://api.z.ai/api/paas/v4"
$env:LLM_MODEL = "glm-5.4"
```

Try the seven cases that used vision or model-written explanations first:

```powershell
python main.py --dataset ..\dataset --requests ..\dataset\marketing_requests.csv `
  --out ..\glm54-smoke.csv --cases case_126,case_127,case_241,case_391,case_435,case_579,case_588 `
  --workers 1 --traces traces-glm54-smoke --usage-dir traces-glm54-smoke\usage
```

After reviewing that run, a complete 500-case run uses a fresh output and trace directory:

```powershell
python main.py --dataset ..\dataset --requests ..\dataset\marketing_requests.csv `
  --out ..\glm54-output.csv --workers 2 --traces traces-glm54 --usage-dir traces-glm54\usage `
  --tokens-per-minute 6000
```

Generate the evaluation and token report for that run:

```powershell
python evaluation/main.py --dataset ..\dataset --requests ..\dataset\marketing_requests.csv `
  --output ..\glm54-output.csv --traces traces-glm54 --judge none --report evaluation\glm54-evaluation.md
python evaluation/usage_report.py --usage "traces-glm54/usage/*.jsonl" --requests 500 `
  --report evaluation\glm54-usage.md
```

The endpoint account must expose `glm-5.4` and accept image inputs for the creative-review cases. Confirm those capabilities with the account before the full run. Clear the key from the current PowerShell process when finished:

```powershell
Remove-Item Env:LLM_API_KEY
Remove-Item Env:ORCHESTRATE_LLM_BACKEND
Remove-Item Env:LLM_BASE_URL
Remove-Item Env:LLM_MODEL
```
