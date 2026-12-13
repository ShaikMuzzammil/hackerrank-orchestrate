# Supplied dataset inventory

Generated from the local challenge dataset with read-only CSV and SQLite inspection. Counts below describe these supplied files; they do not certify hidden data or the live evaluator.

## Request files

| File | Rows | Columns | Unique case IDs | Duplicate IDs | Blank cells |
| --- | ---: | ---: | ---: | ---: | ---: |
| marketing_requests.csv | 500 | 13 | 500 | 0 | 954 |
| sample_marketing_requests.csv | 37 | 13 | 37 | 0 | 72 |
| sample_output.csv | 37 | 8 | 37 | 0 | 0 |

Sample request/output case IDs agree exactly: yes (37 shared IDs). Scored IDs overlapping the separately named sample IDs: 0 of 37. Dataset files total 26,283,365 bytes; 30 campaign briefs; 88 media files (23,412,768 bytes).

Blank cells are counted, not presumed invalid: the request schema permits optional fields, and unavailable values remain blank/null as specified.

## SQLite databases

| Database | Integrity | Expected table | Tables (rows; null cells) | Foreign-key violations |
| --- | --- | --- | --- | ---: |
| case_scopes.sqlite | ok | yes | case_scopes (1239; 685 nulls) | 0 |
| delivery_report.sqlite | ok | yes | delivery_report (2155; 1252 nulls) | 0 |
| outcome_reports.sqlite | ok | yes | outcome_reports (4571; 8620 nulls) | 0 |
| secondary_reports.sqlite | ok | yes | secondary_reports (2193; 2193 nulls) | 0 |
| ad_limits.sqlite | ok | yes | ad_limits (792; 774 nulls) | 0 |
| ab_tests.sqlite | ok | yes | ab_tests (210; 0 nulls) | 0 |
| video_segment_metrics.sqlite | ok | yes | video_segment_metrics (594; 0 nulls) | 0 |
| ads.sqlite | ok | yes | ads (221; 21 nulls) | 0 |

## Join and media checks

| Check | Orphan or missing count |
| --- | ---: |
| scope rows without a scored/sample case ID (includes null case IDs) | 45 |
| deliveries without scope | 0 |
| deliveries without ad | 0 |
| outcomes without delivery | 0 |
| secondary without delivery | 0 |
| limits without scope | 0 |
| limits without ad | 0 |
| test arms without delivery | 0 |
| video segments without delivery | 0 |
| ad creative references without a file | 0 of 240 |

## Field-level blank counts

```text
marketing_requests.csv
  outcome_value_usd: 464
  incentive_cost_usd: 490
sample_marketing_requests.csv
  outcome_value_usd: 35
  incentive_cost_usd: 37
sample_output.csv
```

A clean SQLite integrity check does not prove that the agent interpreted every business rule correctly; the separate evaluator and mutation tests cover the submitted plan.
