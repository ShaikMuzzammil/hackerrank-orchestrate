"""Evidence retrieval tools for the campaign-planning agent.

The tools are deliberately small and read-only. Every query accepts an ``as_of``
cutoff, and pending rows never become confirmed merely because a later row exists
outside that cutoff.
"""

from __future__ import annotations

import csv
import mimetypes
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterable


def _round(value: float | None, digits: int = 2) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


class EvidenceStore:
    """Read the challenge corpus and expose agent-friendly evidence objects."""

    def __init__(self, repo_root: str | Path):
        self.repo_root = Path(repo_root).resolve()
        self.dataset = self.repo_root / "dataset"
        self._brief_cache: dict[str, str] = {}
        self._ad_cache: dict[str, dict[str, Any]] = {}

    def _conn(self, name: str) -> sqlite3.Connection:
        conn = sqlite3.connect(self.dataset / name)
        conn.row_factory = sqlite3.Row
        return conn

    def _all(self, name: str, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        conn = self._conn(name)
        try:
            return [dict(row) for row in conn.execute(sql, tuple(args))]
        finally:
            conn.close()

    def _one(self, name: str, sql: str, args: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self._all(name, sql, args)
        return rows[0] if rows else None

    def load_requests(self, sample: bool = False, limit: int | None = None) -> list[dict[str, str]]:
        filename = "sample_marketing_requests.csv" if sample else "marketing_requests.csv"
        with (self.dataset / filename).open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        return rows[:limit] if limit else rows

    def get_brief(self, campaign_id: str) -> dict[str, Any]:
        if campaign_id not in self._brief_cache:
            for path in sorted((self.dataset / "campaign_briefs").glob("*.md")):
                text = path.read_text(encoding="utf-8")
                if f"`{campaign_id}`" in text:
                    self._brief_cache[campaign_id] = text
                    break
            else:
                self._brief_cache[campaign_id] = ""
        return {"campaign_id": campaign_id, "text": self._brief_cache[campaign_id], "source_id": f"brief-{campaign_id}"}

    def get_scopes(self, case_id: str) -> list[dict[str, Any]]:
        return self._all("case_scopes.sqlite", "select * from case_scopes where case_id=? order by scope_id", (case_id,))

    def get_ads(self, campaign_id: str) -> list[dict[str, Any]]:
        rows = self._all("ads.sqlite", "select * from ads where campaign_id=? order by ad_id", (campaign_id,))
        for row in rows:
            self._ad_cache[row["ad_id"]] = row
        return rows

    def get_ad(self, ad_id: str) -> dict[str, Any] | None:
        if ad_id not in self._ad_cache:
            self._ad_cache[ad_id] = self._one("ads.sqlite", "select * from ads where ad_id=?", (ad_id,)) or {}
        return self._ad_cache.get(ad_id) or None

    def get_deliveries(self, scope_id: str, as_of: str) -> list[dict[str, Any]]:
        return self._all(
            "delivery_report.sqlite",
            "select * from delivery_report where scope_id=? and delivery_date<=? order by delivery_date,delivery_id",
            (scope_id, as_of),
        )

    @staticmethod
    def _latest(rows: list[dict[str, Any]], cutoff: str) -> dict[str, Any] | None:
        visible = [row for row in rows if row.get("reported_on", "") <= cutoff]
        return max(visible, key=lambda row: (row.get("reported_on", ""), row.get("report_id", ""))) if visible else None

    def outcome(self, delivery_id: str, event: str, as_of: str) -> dict[str, Any]:
        rows = self._all("outcome_reports.sqlite", "select * from outcome_reports where delivery_id=? and event=? order by reported_on,report_id", (delivery_id, event))
        row = self._latest(rows, as_of)
        if not row:
            return {"status": "unavailable", "count": None, "source_id": None, "settles_on": None}
        if row["count"] is None:
            status = "pending" if row.get("settles_on") and row["settles_on"] > as_of else "unavailable"
            return {"status": status, "count": None, "source_id": row["report_id"], "settles_on": row.get("settles_on")}
        return {"status": "confirmed", "count": int(row["count"]), "source_id": row["report_id"], "settles_on": None}

    def secondary(self, delivery_id: str, metric: str, as_of: str) -> dict[str, Any]:
        rows = self._all("secondary_reports.sqlite", "select * from secondary_reports where delivery_id=? and metric=? order by reported_on,report_id", (delivery_id, metric))
        row = self._latest(rows, as_of)
        if not row:
            return {"status": "unavailable", "value": None, "numerator": None, "denominator": None, "source_id": None, "settles_on": None}
        if row["numerator"] is None:
            status = "pending" if row.get("settles_on") and row["settles_on"] > as_of else "unavailable"
            return {"status": status, "value": None, "numerator": None, "denominator": row.get("denominator"), "source_id": row["report_id"], "settles_on": row.get("settles_on")}
        denominator = int(row["denominator"] or 0)
        value = (100.0 * int(row["numerator"]) / denominator) if denominator else None
        return {"status": "confirmed" if value is not None else "unavailable", "value": value, "numerator": int(row["numerator"]), "denominator": denominator, "source_id": row["report_id"], "settles_on": None}

    def latest_limit(self, scope_id: str, ad_id: str, as_of: str) -> dict[str, Any] | None:
        rows = self._all(
            "ad_limits.sqlite",
            """select * from ad_limits
               where scope_id=? and ad_id=? and effective_on<=? and reported_on<=?
               order by effective_on desc, reported_on desc, limit_id desc""",
            (scope_id, ad_id, as_of, as_of),
        )
        return rows[0] if rows else None

    def video_segments(self, delivery_id: str, as_of: str) -> list[dict[str, Any]]:
        return self._all("video_segment_metrics.sqlite", "select * from video_segment_metrics where delivery_id=? and reported_on<=? order by segment_start_ms", (delivery_id, as_of))

    def inspect_creative(self, ad_id: str, delivery_ids: list[str], as_of: str) -> dict[str, Any]:
        ad = self.get_ad(ad_id) or {}
        media_path = ad.get("media_path") or ""
        media = self.dataset / media_path if media_path else None
        details: dict[str, Any] = {
            "ad_id": ad_id,
            "ad_copy": ad.get("ad_copy"),
            "cta": ad.get("cta"),
            "media_path": media_path,
            "ad_source": ad.get("ad_source"),
            "brand": ad.get("brand"),
            "media_exists": bool(media and media.is_file()),
            "media_bytes": media.stat().st_size if media and media.is_file() else 0,
            "media_type": mimetypes.guess_type(media_path)[0] if media_path else None,
            "media_source_id": f"creative-{ad_id}",
            "video_segments": [],
        }
        if media and media.is_file():
            with media.open("rb") as handle:
                handle.read(64)
        seen: set[str] = set()
        for delivery_id in delivery_ids:
            for source in self.video_segments(delivery_id, as_of):
                if source["segment_report_id"] in seen:
                    continue
                seen.add(source["segment_report_id"])
                segment = dict(source)
                segment["source_id"] = segment.pop("segment_report_id")
                segment["retention_pct"] = _round(100.0 * segment["playbacks_at_end"] / segment["playbacks_at_start"] if segment["playbacks_at_start"] else None)
                segment["cta_rate_pct"] = _round(100.0 * segment["cta_clicks"] / segment["playbacks_at_end"] if segment.get("cta_clicks") is not None and segment["playbacks_at_end"] else None)
                details["video_segments"].append(segment)
        return details

    def completed_comparisons(self, delivery_ids: set[str], as_of: str) -> list[dict[str, Any]]:
        rows = self._all("ab_tests.sqlite", "select * from ab_tests where reported_on<=? order by comparison_id,arm_id,delivery_id", (as_of,))
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            if row["delivery_id"] in delivery_ids:
                groups[row["comparison_id"]].append(row)
        return [{"comparison_id": key, "rows": value} for key, value in groups.items()]

    def candidates(self, request: dict[str, str]) -> list[dict[str, Any]]:
        cutoff = request["as_of"]
        ads = {ad["ad_id"]: ad for ad in self.get_ads(request["campaign_id"])}
        candidates: list[dict[str, Any]] = []
        for scope in self.get_scopes(request["case_id"]):
            if not scope.get("eligible") or (scope.get("max_spend_usd") or 0) <= 0:
                continue
            deliveries = self.get_deliveries(scope["scope_id"], cutoff)
            by_ad: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for delivery in deliveries:
                if delivery["ad_id"] in ads:
                    by_ad[delivery["ad_id"]].append(delivery)
            for ad_id, ad_deliveries in sorted(by_ad.items()):
                outcomes = [self.outcome(d["delivery_id"], request["success_event"], cutoff) for d in ad_deliveries]
                secondary = [self.secondary(d["delivery_id"], request["secondary_metric"], cutoff) for d in ad_deliveries]
                outcome_status = "confirmed"
                if not outcomes:
                    outcome_status = "unavailable"
                elif any(item["status"] == "pending" for item in outcomes):
                    outcome_status = "pending"
                elif any(item["status"] != "confirmed" for item in outcomes):
                    outcome_status = "unavailable"
                secondary_status = "confirmed"
                if not secondary:
                    secondary_status = "unavailable"
                elif any(item["status"] == "pending" for item in secondary):
                    secondary_status = "pending"
                elif any(item["status"] != "confirmed" for item in secondary):
                    secondary_status = "unavailable"
                numerator = sum(item["numerator"] for item in secondary if item["numerator"] is not None)
                denominator = sum(item["denominator"] for item in secondary if item["denominator"] is not None)
                secondary_value = 100.0 * numerator / denominator if secondary_status == "confirmed" and denominator else None
                spend = sum(float(d["spend_usd"]) for d in ad_deliveries)
                qualifying = sum(int(item["count"]) for item in outcomes if item["count"] is not None)
                limit_row = self.latest_limit(scope["scope_id"], ad_id, cutoff)
                cap_values = [float(scope["max_spend_usd"])]
                if limit_row:
                    if limit_row.get("max_spend_usd") is not None:
                        cap_values.append(float(limit_row["max_spend_usd"]))
                cap = min(cap_values)
                candidate = {
                    "ad_id": ad_id,
                    "scope": scope,
                    "ad": ads[ad_id],
                    "deliveries": ad_deliveries,
                    "delivery_ids": [d["delivery_id"] for d in ad_deliveries],
                    "spend_usd": spend,
                    "qualifying_outcomes": qualifying,
                    "outcomes": outcomes,
                    "outcome_status": outcome_status,
                    "secondary": secondary,
                    "secondary_status": secondary_status,
                    "secondary_value": secondary_value,
                    "limit_row": limit_row,
                    "cap_usd": cap,
                    "evidence": {
                        "scope_id": scope["scope_id"],
                        "delivery_ids": [d["delivery_id"] for d in ad_deliveries],
                        "outcome_ids": [x["source_id"] for x in outcomes if x.get("source_id")],
                        "secondary_ids": [x["source_id"] for x in secondary if x.get("source_id")],
                        "limit_id": limit_row["limit_id"] if limit_row else None,
                        "ad_id": ad_id,
                    },
                }
                candidate["creative"] = self.inspect_creative(ad_id, candidate["delivery_ids"], cutoff)
                candidates.append(candidate)
        return candidates

    def case_bundle(self, request: dict[str, str]) -> dict[str, Any]:
        candidates = self.candidates(request)
        delivery_ids = {delivery_id for item in candidates for delivery_id in item["delivery_ids"]}
        return {"request": request, "brief": self.get_brief(request["campaign_id"]), "scopes": self.get_scopes(request["case_id"]), "candidates": candidates, "comparisons": self.completed_comparisons(delivery_ids, request["as_of"])}

    @staticmethod
    def bundle_for_prompt(bundle: dict[str, Any]) -> dict[str, Any]:
        """Return a compact, secret-free evidence bundle for an optional LLM."""
        return {
            "request": bundle["request"],
            "brief": bundle["brief"]["text"],
            "scopes": bundle["scopes"],
            "candidates": [
                {
                    "ad_id": c["ad_id"],
                    "scope_id": c["scope"]["scope_id"],
                    "region": c["scope"]["region"],
                    "cap_usd": c["cap_usd"],
                    "spend_usd": c["spend_usd"],
                    "qualifying_outcomes": c["qualifying_outcomes"],
                    "outcome_status": c["outcome_status"],
                    "secondary_metric": bundle["request"]["secondary_metric"],
                    "secondary_value": c["secondary_value"],
                    "secondary_status": c["secondary_status"],
                    "ad_copy": c["ad"].get("ad_copy"),
                    "cta": c["ad"].get("cta"),
                    "media_path": c["ad"].get("media_path"),
                    "evidence": c["evidence"],
                    "video_segments": c["creative"].get("video_segments", []),
                }
                for c in bundle["candidates"]
            ],
            "comparisons": bundle["comparisons"],
        }
