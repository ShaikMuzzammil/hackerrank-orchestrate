#!/usr/bin/env python3
"""Inventory and integrity-check the supplied Orchestrate dataset."""
from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.store import DB_FILES


def csv_info(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
    ids = [r.get("case_id") for r in rows]
    counts = Counter(ids)
    blanks = {name: sum(1 for row in rows if row.get(name) in (None, "")) for name in (reader.fieldnames or [])}
    return {"rows": len(rows), "columns": reader.fieldnames or [], "unique_ids": len(set(ids)),
            "duplicate_ids": sum(n - 1 for n in counts.values() if n > 1), "blank_cells": blanks}


def inspect_database(path, table_name):
    con = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        foreign_key_errors = con.execute("PRAGMA foreign_key_check").fetchall()
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        table_results = []
        all_rows = {}
        for name in names:
            columns = [dict(cid=r[0], name=r[1], type=r[2], notnull=bool(r[3]), primary_key=bool(r[5]))
                       for r in con.execute(f'PRAGMA table_info("{name}")')]
            rows = [dict(r) for r in con.execute(f'SELECT * FROM "{name}"')]
            all_rows[name] = rows
            nulls = sum(value is None for row in rows for value in row.values())
            table_results.append({"name": name, "rows": len(rows), "columns": columns, "null_cells": nulls})
        expected_table = table_name in names
        return {"integrity": integrity, "foreign_key_errors": len(foreign_key_errors), "tables": table_results,
                "rows": all_rows, "expected_table_present": expected_table}
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset", required=True, type=Path)
    ap.add_argument("--report", required=True, type=Path)
    args = ap.parse_args(argv)
    dataset = args.dataset.resolve()
    request = csv_info(dataset / "marketing_requests.csv")
    sample = csv_info(dataset / "sample_marketing_requests.csv")
    sample_output = csv_info(dataset / "sample_output.csv")
    db_results = {name: inspect_database(dataset / filename, name) for name, filename in DB_FILES.items()}

    ids = {r["case_id"] for r in csv.DictReader((dataset / "marketing_requests.csv").open(encoding="utf-8-sig", newline=""))}
    sample_ids = {r["case_id"] for r in csv.DictReader((dataset / "sample_marketing_requests.csv").open(encoding="utf-8-sig", newline=""))}
    sample_output_ids = {r["case_id"] for r in csv.DictReader((dataset / "sample_output.csv").open(encoding="utf-8-sig", newline=""))}
    ads = db_results["ads"]["rows"].get("ads", [])
    scopes = db_results["case_scopes"]["rows"].get("case_scopes", [])
    deliveries = db_results["delivery_report"]["rows"].get("delivery_report", [])
    outcomes = db_results["outcome_reports"]["rows"].get("outcome_reports", [])
    secondary = db_results["secondary_reports"]["rows"].get("secondary_reports", [])
    limits = db_results["ad_limits"]["rows"].get("ad_limits", [])
    tests = db_results["ab_tests"]["rows"].get("ab_tests", [])
    segments = db_results["video_segment_metrics"]["rows"].get("video_segment_metrics", [])
    media_refs = [line.strip() for a in ads for line in str(a.get("media_path") or "").splitlines() if line.strip()]
    missing_media = [ref for ref in media_refs if not (dataset / ref).is_file()]

    scope_ids = {str(r.get("scope_id")) for r in scopes}
    ad_ids = {str(r.get("ad_id")) for r in ads}
    delivery_ids = {str(r.get("delivery_id")) for r in deliveries}
    orphans = {
        "scope rows without a scored/sample case ID (includes null case IDs)": sum(r.get("case_id") not in ids | sample_ids for r in scopes),
        "deliveries_without_scope": sum(str(r.get("scope_id")) not in scope_ids for r in deliveries),
        "deliveries_without_ad": sum(str(r.get("ad_id")) not in ad_ids for r in deliveries),
        "outcomes_without_delivery": sum(str(r.get("delivery_id")) not in delivery_ids for r in outcomes),
        "secondary_without_delivery": sum(str(r.get("delivery_id")) not in delivery_ids for r in secondary),
        "limits_without_scope": sum(str(r.get("scope_id")) not in scope_ids for r in limits),
        "limits_without_ad": sum(str(r.get("ad_id")) not in ad_ids for r in limits),
        "test_arms_without_delivery": sum(str(r.get("delivery_id")) not in delivery_ids for r in tests),
        "video_segments_without_delivery": sum(str(r.get("delivery_id")) not in delivery_ids for r in segments),
    }
    media_dir = dataset / "media"
    media_files = [p for p in media_dir.rglob("*") if p.is_file()] if media_dir.is_dir() else []
    briefs = list((dataset / "campaign_briefs").glob("*.md"))
    total_bytes = sum(p.stat().st_size for p in dataset.rglob("*") if p.is_file())

    lines = ["# Supplied dataset inventory", "",
             "Generated from the local challenge dataset with read-only CSV and SQLite inspection. Counts below describe these supplied files; they do not certify hidden data or the live evaluator.", "",
             "## Request files", "",
             "| File | Rows | Columns | Unique case IDs | Duplicate IDs | Blank cells |", "| --- | ---: | ---: | ---: | ---: | ---: |",
             f"| marketing_requests.csv | {request['rows']} | {len(request['columns'])} | {request['unique_ids']} | {request['duplicate_ids']} | {sum(request['blank_cells'].values())} |",
             f"| sample_marketing_requests.csv | {sample['rows']} | {len(sample['columns'])} | {sample['unique_ids']} | {sample['duplicate_ids']} | {sum(sample['blank_cells'].values())} |",
             f"| sample_output.csv | {sample_output['rows']} | {len(sample_output['columns'])} | {sample_output['unique_ids']} | {sample_output['duplicate_ids']} | {sum(sample_output['blank_cells'].values())} |", "",
             f"Sample request/output case IDs agree exactly: {'yes' if sample_ids == sample_output_ids else 'NO'} ({len(sample_ids & sample_output_ids)} shared IDs). Scored IDs overlapping the separately named sample IDs: {len(ids & sample_ids)} of {len(sample_ids)}. Dataset files total {total_bytes:,} bytes; {len(briefs)} campaign briefs; {len(media_files)} media files ({sum(p.stat().st_size for p in media_files):,} bytes).", "",
             "Blank cells are counted, not presumed invalid: the request schema permits optional fields, and unavailable values remain blank/null as specified.", "",
             "## SQLite databases", "", "| Database | Integrity | Expected table | Tables (rows; null cells) | Foreign-key violations |", "| --- | --- | --- | --- | ---: |"]
    for name, filename in DB_FILES.items():
        db = db_results[name]
        summary = "; ".join(f"{t['name']} ({t['rows']}; {t['null_cells']} nulls)" for t in db["tables"])
        lines.append(f"| {filename} | {db['integrity']} | {'yes' if db['expected_table_present'] else 'NO'} | {summary} | {db['foreign_key_errors']} |")
    lines += ["", "## Join and media checks", "", "| Check | Orphan or missing count |", "| --- | ---: |"]
    lines += [f"| {name.replace('_', ' ')} | {count} |" for name, count in orphans.items()]
    lines.append(f"| ad creative references without a file | {len(missing_media)} of {len(media_refs)} |")
    if missing_media:
        lines += ["", "Missing media references:", ""] + [f"- `{x}`" for x in sorted(set(missing_media))]
    lines += ["", "## Field-level blank counts", "", "```text"]
    for name, info in (("marketing_requests.csv", request), ("sample_marketing_requests.csv", sample),
                       ("sample_output.csv", sample_output)):
        lines.append(name)
        lines.extend(f"  {column}: {count}" for column, count in info["blank_cells"].items() if count)
    lines += ["```", "", "A clean SQLite integrity check does not prove that the agent interpreted every business rule correctly; the separate evaluator and mutation tests cover the submitted plan.", ""]
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(lines), encoding="utf-8")
    print(f"inventory written: {args.report}; {request['rows']} scored requests, {len(db_results)} databases, {len(missing_media)} missing media references")


if __name__ == "__main__":
    main()
