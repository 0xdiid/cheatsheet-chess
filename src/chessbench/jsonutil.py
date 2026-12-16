"""Extract a JSON object from free-form LLM output."""

from __future__ import annotations

import json
import re


class JsonExtractError(ValueError):
    pass


_FENCE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.DOTALL)


def extract_json(text: str) -> dict:
    """Best-effort extraction of a single JSON object from model output.

    Tries: whole text, fenced code blocks, then the outermost brace span.
    """
    candidates: list[str] = [text.strip()]
    candidates += [m.group(1).strip() for m in _FENCE.finditer(text)]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])

    last_err: Exception | None = None
    for cand in candidates:
        if not cand.startswith("{"):
            continue
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError as e:
            last_err = e
            continue
        if isinstance(obj, dict):
            return obj
    raise JsonExtractError(f"no JSON object found in output ({last_err})")
