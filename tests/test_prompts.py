from chessbench import prompts
from chessbench.config import Config
from chessbench.harness.runner import _self_report
from chessbench.schema import Constitution


def _constitution(n_rules: int = 3, statement_words: int = 10) -> Constitution:
    statement = " ".join(["word"] * (statement_words - 1)) + " move."
    return Constitution.model_validate(
        {
            "name": "t",
            "definitions": [{"term": "thing", "definition": "a defined thing"}],
            "rules": [{"statement": f"Rule {i}: {statement}"} for i in range(n_rules)],
        }
    )


def test_scoring_brief_renders_config_numbers():
    cfg = Config()
    brief = prompts.scoring_brief(cfg)
    assert "{" not in brief.replace("{ ", "")  # no unfilled placeholders
    assert f"{cfg.word_budget} words" in brief
    assert f"{cfg.move_timeout:g}" in brief
    for opp in cfg.opponents:
        assert opp.name in brief


def test_scoring_brief_no_budget():
    cfg = Config(word_budget=0)
    assert "no hard cap" in prompts.scoring_brief(cfg)


def test_bench_prompt_includes_scoring():
    cfg = Config()
    for mode in ("single", "tools"):
        p = prompts.bench_prompt(mode, cfg)
        assert "{SCORING}" not in p
        assert "composite" in p


def test_refine_prompt_includes_stats():
    cfg = Config()
    p = prompts.refine_prompt("{}", 2, 3, cfg, "STATS-SENTINEL")
    assert "STATS-SENTINEL" in p
    assert "{STATS}" not in p
    assert "cycle 2 of 3" in p


def test_bench_prompt_note_slot():
    cfg = Config()
    assert "NOTE-SENTINEL" in prompts.bench_prompt("tools", cfg, note="NOTE-SENTINEL")
    assert "{NOTE}" not in prompts.bench_prompt("tools", cfg)
    assert "{NOTE}" not in prompts.bench_prompt("single", cfg, note="ignored")


def test_refine_tools_prompt_includes_stats_and_note():
    cfg = Config()
    p = prompts.refine_tools_prompt(2, 3, cfg, "STATS-SENTINEL", note="NOTE-SENTINEL")
    assert "STATS-SENTINEL" in p
    assert "NOTE-SENTINEL" in p
    assert "{STATS}" not in p and "{NOTE}" not in p
    assert "cycle 2 of 3" in p
    assert "constitution.json" in p


def test_apply_word_budget_noop_within_budget():
    c = _constitution()
    trimmed, rules_dropped, defs_dropped = c.apply_word_budget(10_000)
    assert trimmed is c
    assert (rules_dropped, defs_dropped) == (0, 0)


def test_apply_word_budget_rejects_oversized_rules_without_trimming():
    import pytest
    c = _constitution(n_rules=10, statement_words=20)
    budget = 100
    original = c.model_dump()
    with pytest.raises(ValueError, match="repair"):
        c.apply_word_budget(budget)
    assert c.model_dump() == original


def test_apply_word_budget_rejects_one_oversized_rule():
    import pytest
    c = _constitution(n_rules=1, statement_words=50)
    with pytest.raises(ValueError, match="exceeding"):
        c.apply_word_budget(10)
    assert len(c.rules) == 1 and len(c.definitions) == 1


def test_self_report_flags_budget_and_lint():
    cfg = Config(word_budget=5)
    c = Constitution.model_validate(
        {
            "name": "t",
            "definitions": [],
            "rules": [{"statement": "Occupy every outpost with a knight immediately and permanently."}],
        }
    )
    report = _self_report(c, cfg)
    assert "OVER the 5-word budget" in report
    assert "outpost" in report
