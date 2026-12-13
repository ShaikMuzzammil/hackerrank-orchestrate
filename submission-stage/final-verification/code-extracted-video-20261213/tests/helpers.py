"""Shared helpers for the regression tests.

The tests read the published dataset; its directory is taken from the environment variable
``ORCHESTRATE_DATASET`` or from the default ``<repo>/dataset`` next to ``code/``. When the dataset is
not present the tests that need it are skipped rather than failed.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

DATASET = Path(os.environ.get("ORCHESTRATE_DATASET") or (CODE.parent / "dataset"))
HAS_DATASET = (DATASET / "marketing_requests.csv").is_file() and (DATASET / "outcome_reports.sqlite").is_file()

REQUIRES_DATASET = unittest.skipUnless(HAS_DATASET, f"dataset not found at {DATASET} (set ORCHESTRATE_DATASET)")


def store():
    from tools.store import Store
    return Store(str(DATASET))


def requests(name="marketing_requests.csv"):
    from tools.store import read_requests
    return read_requests(str(DATASET / name))


def solve_offline(st, req):
    """Plan one request with the tools alone and return (directive, plan, pack)."""
    from agent import analyst, reader
    from tools import planner as P
    from tools.evidence import build_pack
    pack = build_pack(st, req)
    directive = reader.merge(analyst.cross_check(analyst.fallback_directive(pack, st), st, pack), reader.read_request(st, pack))[0]
    analyst.offline_verdicts(st, pack, directive)
    return directive, P.plan(st, pack, directive), pack


def directive_sources(pack):
    """The literal text a directive may be grounded in: the question plus every signed note in force."""
    text = [pack["req"].get("question") or ""]
    for p in pack["placements"]:
        for row in [p["ad_limit"]["current"]] + list(p["ad_limit"].get("superseded") or []):
            if row and row.get("reason"):
                text.append(row["reason"])
    return "\n".join(text)
