import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from chessbench.jsonutil import JsonExtractError, extract_json
from chessbench.schema import Constitution
from chessbench.validation import lint

SAMPLE = Path(__file__).parent.parent / "examples" / "sample_constitution.json"


def test_sample_constitution_validates():
    c = Constitution.model_validate(json.loads(SAMPLE.read_text()))
    assert c.name == "Simple Material Constitution"
    assert c.total_rule_count() > c.top_level_rule_count()
    assert "hanging piece" in c.terms()


def test_extra_fields_rejected():
    with pytest.raises(ValidationError):
        Constitution.model_validate(
            {"name": "x", "definitions": [], "rules": [{"statement": "s"}], "extra": 1}
        )


def test_empty_rules_rejected():
    with pytest.raises(ValidationError):
        Constitution.model_validate({"name": "x", "definitions": [], "rules": []})


def test_lint_flags_undefined_jargon():
    c = Constitution.model_validate(
        {
            "name": "x",
            "definitions": [],
            "rules": [{"statement": "Put all knights on outposts when possible."}],
        }
    )
    warnings = lint(c)
    assert any(w.term == "outpost" for w in warnings)


def test_lint_quiet_when_defined():
    c = Constitution.model_validate(
        {
            "name": "x",
            "definitions": [{"term": "outpost", "definition": "a square on ranks 4-6 defended by my pawn"}],
            "rules": [{"statement": "Put all knights on outposts when possible."}],
        }
    )
    assert not any(w.term == "outpost" for w in lint(c))


def test_extract_json_fenced():
    text = 'Here you go:\n```json\n{"a": 1}\n```\nthanks'
    assert extract_json(text) == {"a": 1}


def test_extract_json_bare_braces():
    assert extract_json('prefix {"a": {"b": 2}} suffix') == {"a": {"b": 2}}


def test_extract_json_failure():
    with pytest.raises(JsonExtractError):
        extract_json("no json here")
