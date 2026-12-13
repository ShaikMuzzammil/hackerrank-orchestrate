"""Read-only data access for the Orchestrate campaign dataset.

Every table is small (a few thousand rows), so each SQLite file is loaded once
into memory and indexed in Python. Connections are opened with ``mode=ro`` so
the agent can never modify the client's records.
"""
from __future__ import annotations

import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

DB_FILES = {
    "case_scopes": "case_scopes.sqlite",
    "delivery_report": "delivery_report.sqlite",
    "outcome_reports": "outcome_reports.sqlite",
    "secondary_reports": "secondary_reports.sqlite",
    "ad_limits": "ad_limits.sqlite",
    "ab_tests": "ab_tests.sqlite",
    "video_segment_metrics": "video_segment_metrics.sqlite",
    "ads": "ads.sqlite",
}


class Store:
    """Indexes the dataset and answers lookups by id, scope, case or campaign."""

    def __init__(self, dataset_dir):
        self.dir = Path(dataset_dir)
        self.tables = {name: self._load(name) for name in DB_FILES}
        self.ads = {a["ad_id"]: a for a in self.tables["ads"]}
        self.scopes_by_id = {s["scope_id"]: s for s in self.tables["case_scopes"]}
        self.scopes_by_case = defaultdict(list)
        for s in self.tables["case_scopes"]:
            self.scopes_by_case[s["case_id"]].append(s)
        self.deliveries_by_id = {d["delivery_id"]: d for d in self.tables["delivery_report"]}
        self.deliveries_by_scope = defaultdict(list)
        self.deliveries_by_ad = defaultdict(list)
        for d in self.tables["delivery_report"]:
            self.deliveries_by_scope[d["scope_id"]].append(d)
            self.deliveries_by_ad[d["ad_id"]].append(d)
        self.outcomes_by_delivery = defaultdict(list)
        for r in self.tables["outcome_reports"]:
            self.outcomes_by_delivery[r["delivery_id"]].append(r)
        self.secondary_by_delivery = defaultdict(list)
        for r in self.tables["secondary_reports"]:
            self.secondary_by_delivery[r["delivery_id"]].append(r)
        self.limits_by_scope_ad = defaultdict(list)
        for r in self.tables["ad_limits"]:
            self.limits_by_scope_ad[(r["scope_id"], r["ad_id"])].append(r)
        self.segments_by_delivery = defaultdict(list)
        for r in self.tables["video_segment_metrics"]:
            self.segments_by_delivery[r["delivery_id"]].append(r)
        self.tests_by_id = defaultdict(list)
        self.tests_by_delivery = {}
        for r in self.tables["ab_tests"]:
            self.tests_by_id[r["comparison_id"]].append(r)
            self.tests_by_delivery[r["delivery_id"]] = r["comparison_id"]
        self._briefs = {}

    def _load(self, name):
        con = sqlite3.connect(f"file:{self.dir / DB_FILES[name]}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(f"SELECT * FROM {name}")]
        finally:
            con.close()

    # ---- scopes and deliveries -------------------------------------------------
    def scopes(self, case_id):
        return sorted(self.scopes_by_case.get(case_id, []), key=lambda s: s["scope_id"])

    def scope(self, scope_id):
        return self.scopes_by_id.get(scope_id)

    def deliveries(self, scope_id):
        return sorted(self.deliveries_by_scope.get(scope_id, []), key=lambda d: (d["delivery_date"], d["delivery_id"]))

    def delivery(self, delivery_id):
        return self.deliveries_by_id.get(delivery_id)

    def ad(self, ad_id):
        return self.ads.get(ad_id)

    def ads_for_campaign(self, campaign_id):
        return [a for a in self.ads.values() if a["campaign_id"] == campaign_id]

    def outcome_rows(self, delivery_id):
        return sorted(self.outcomes_by_delivery.get(delivery_id, []), key=lambda r: (r["reported_on"], r["report_id"]))

    def secondary_rows(self, delivery_id):
        return sorted(self.secondary_by_delivery.get(delivery_id, []), key=lambda r: (r["reported_on"], r["report_id"]))

    def ad_limit_rows(self, scope_id, ad_id):
        return sorted(self.limits_by_scope_ad.get((scope_id, ad_id), []), key=lambda r: (r["effective_on"], r["reported_on"], r["limit_id"]))

    def video_segments(self, delivery_id):
        return sorted(self.segments_by_delivery.get(delivery_id, []), key=lambda r: r["segment_start_ms"])

    def ab_test(self, comparison_id):
        return sorted(self.tests_by_id.get(comparison_id, []), key=lambda r: r["arm_id"])

    def ab_tests_for_case(self, case_id):
        """Comparisons whose arms include a delivery from one of the case's scopes."""
        scope_ids = {s["scope_id"] for s in self.scopes(case_id)}
        found = []
        for d in self.tables["delivery_report"]:
            if d["scope_id"] in scope_ids and d["delivery_id"] in self.tests_by_delivery:
                cid = self.tests_by_delivery[d["delivery_id"]]
                if cid not in found:
                    found.append(cid)
        return found

    # ---- briefs and media ------------------------------------------------------
    def brief(self, campaign_id):
        if campaign_id not in self._briefs:
            path = None
            for p in (self.dir / "campaign_briefs").glob("*.md"):
                text = p.read_text(encoding="utf-8")
                m = re.search(r"\*\*Campaign ID\*\*\s*`([^`]+)`", text)
                if m and m.group(1) == campaign_id:
                    path, raw = p, text
                    break
            if path is None:
                self._briefs[campaign_id] = {"campaign_id": campaign_id, "raw": ""}
            else:
                fields = {}
                for line in raw.splitlines():
                    m = re.match(r"- \*\*(.+?)\*\*\s*(.*)", line)
                    if m:
                        fields[m.group(1).strip()] = m.group(2).strip()
                self._briefs[campaign_id] = {"campaign_id": campaign_id, "raw": raw, "fields": fields}
        return self._briefs[campaign_id]

    def media_path(self, ad_id):
        ad = self.ads.get(ad_id) or {}
        rel = ad.get("media_path") or ""
        return (self.dir / rel) if rel else None


def read_requests(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def fmt_money(x):
    return f"${x:,.2f}" if isinstance(x, float) and x != int(x) else f"${x:,.0f}"
