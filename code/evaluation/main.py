"""Independent structural and evidence evaluator for generated plans."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import EvidenceStore


HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
JSON_COLUMNS = ["allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json"]
csv.field_size_limit(10_000_000)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))
csv.field_size_limit(10_000_000)

def evaluate_row(row: dict[str, str], request: dict[str, str], store: EvidenceStore) -> tuple[str, list[str]]:
    issues: list[str] = []
    bundle = store.case_bundle(request)
    lookup = {(c["ad_id"], c["scope"]["scope_id"]): c for c in bundle["candidates"]}
    parsed: dict[str, Any] = {}
    for column in JSON_COLUMNS:
        try:
            parsed[column] = json.loads(row.get(column, ""))
            if not isinstance(parsed[column], list):
                issues.append(f"{column} is not an array")
        except json.JSONDecodeError:
            issues.append(f"{column} is invalid JSON")
    try:
        budget = float(request["budget_usd"])
        unallocated = float(row["unallocated_budget_usd"])
    except (KeyError, ValueError):
        budget, unallocated = 0.0, -1.0
        issues.append("budget field is not numeric")
    total = 0.0
    scope_used: dict[str, float] = defaultdict(float)
    for allocation in parsed.get("allocations_json", []):
        try:
            ad_id = allocation["ad_variant_id"]
            scope_id = allocation["scope"]["scope_id"]
            amount = float(allocation["allocation_usd"])
        except (KeyError, TypeError, ValueError):
            issues.append("malformed allocation")
            continue
        total += amount
        scope_used[scope_id] += amount
        candidate = lookup.get((ad_id, scope_id))
        if candidate is None:
            issues.append(f"{ad_id}/{scope_id} is not an evidence-backed candidate")
        else:
            if candidate["outcome_status"] != "confirmed" or candidate["secondary_status"] != "confirmed":
                issues.append(f"{ad_id}/{scope_id} uses unsettled evidence")
            sec = candidate["secondary_value"]
            limit = float(request["secondary_limit_pct"])
            if sec is None or (request["secondary_operator"] == "<=" and sec > limit) or (request["secondary_operator"] == ">=" and sec < limit):
                issues.append(f"{ad_id}/{scope_id} violates secondary limit")
            if amount > candidate["cap_usd"] + 1e-6:
                issues.append(f"{ad_id}/{scope_id} exceeds current cap")
            if amount < -1e-6:
                issues.append(f"{ad_id}/{scope_id} has negative allocation")
    if total > budget + 1e-6:
        issues.append("allocated amount exceeds budget")
    scope_caps = {c["scope"]["scope_id"]: float(c["scope"]["max_spend_usd"]) for c in bundle["candidates"]}
    for scope_id, used in scope_used.items():
        if used > scope_caps.get(scope_id, 0.0) + 1e-6:
            issues.append(f"scope {scope_id} aggregate allocation exceeds cap")
    if abs(unallocated - (budget - total)) > 0.01:
        issues.append("budget does not reconcile")
    if not row.get("rationale", "").strip():
        issues.append("missing rationale")
    if not parsed.get("evidence_refs_json"):
        issues.append("missing evidence references")
    allowed = {request["case_id"]}
    for candidate in bundle["candidates"]:
        allowed.update(candidate["evidence"]["outcome_ids"])
        allowed.update(candidate["evidence"]["secondary_ids"])
        if candidate["evidence"].get("limit_id"):
            allowed.add(candidate["evidence"]["limit_id"])
        allowed.update({candidate["scope"]["scope_id"], f"creative-{candidate['ad_id']}"})
        allowed.update(x["source_id"] for x in candidate["creative"].get("video_segments", []))
    allowed.update(comparison["comparison_id"] for comparison in bundle["comparisons"])
    for reference in parsed.get("evidence_refs_json", []):
        if isinstance(reference, dict) and reference.get("source_id") not in allowed and not str(reference.get("source_id", "")).startswith("brief-"):
            issues.append(f"unknown evidence source {reference.get('source_id')}")
    return ("FAIL" if issues else "PASS"), issues


def run(repo_root: Path, sample: bool, output: Path, judge: bool = False) -> tuple[int, int, int]:
    store = EvidenceStore(repo_root)
    requests = {row["case_id"]: row for row in store.load_requests(sample=sample)}
    rows = read_rows(output)
    verdicts: list[tuple[str, str, list[str]]] = []
    structural_fail = False
    if rows and list(rows[0].keys()) != HEADER:
        print(f"FAIL header: {list(rows[0].keys())}")
        structural_fail = True
    if len(rows) != len(requests):
        print(f"FAIL row count: got {len(rows)}, expected {len(requests)}")
        structural_fail = True
    for row in rows:
        case_id = row.get("case_id", "")
        if case_id not in requests:
            verdicts.append((case_id, "FAIL", ["case_id is not in input requests"]))
        else:
            verdict, issues = evaluate_row(row, requests[case_id], store)
            verdicts.append((case_id, verdict, issues))
    report = ["# Evaluation", "", "| case_id | verdict | reason |", "|---|---|---|"]
    for case_id, verdict, issues in verdicts:
        reason = "; ".join(issues) if issues else "Evidence, cutoff, caps, secondary limit, and budget reconciliation checks passed."
        report.append(f"| {case_id} | {verdict} | {reason.replace('|', '/') } |")
    report.extend(["", f"Scored cases: {len(verdicts)}", f"PASS: {sum(v == 'PASS' for _, v, _ in verdicts)}", f"WARN: {sum(v == 'WARN' for _, v, _ in verdicts)}", f"FAIL: {sum(v == 'FAIL' for _, v, _ in verdicts)}"])
    (repo_root / "code" / "evaluation" / "evaluation.md").write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    counts = {v: sum(item[1] == v for item in verdicts) for v in ("PASS", "WARN", "FAIL")}
    print(f"PASS={counts['PASS']} WARN={counts['WARN']} FAIL={counts['FAIL']} rows={len(rows)}")
    if judge:
        print("judge=not run (no independent judge key configured; structural evaluator remains authoritative)")
    return counts["PASS"], counts["WARN"], counts["FAIL"] + int(structural_fail)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--judge", action="store_true")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[2]
    output = args.output or repo_root / "output.csv"
    _, _, fails = run(repo_root, args.sample, output, args.judge)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
