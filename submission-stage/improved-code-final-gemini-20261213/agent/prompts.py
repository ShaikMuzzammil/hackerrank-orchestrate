"""Prompt templates live in ``prompts/*.md`` so reviewers can read them without reading code."""
from __future__ import annotations

import re
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


def load(name):
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def fill(template, **values):
    out = template
    for key, val in values.items():
        out = out.replace("{{" + key + "}}", "" if val is None else str(val))
    left = sorted(set(re.findall(r"\{\{(\w+)\}\}", out)))
    if left:
        raise ValueError(f"prompt placeholders without a value: {left}")
    return out
