import json
from pathlib import Path

from chessbench.config import Config
from chessbench.leaderboard import (
    LeaderboardEntry, append_entry, entry_from_aggregate, error_entry,
    load_entries, render_table,
)
from chessbench.scoring.aggregate import aggregate_reports
from chessbench.schema import Constitution, FallbackCounts, GameRecord
from chessbench.scoring.score import compile_report

SAMPLE = Path(__file__).parent.parent / "examples" / "sample_constitution.json"


def _report():
    constitution = Constitution.model_validate(json.loads(SAMPLE.read_text()))
    games = [GameRecord(
        opponent="x", opponent_elo=800.0, bot_color="white", result=0.5,
        termination="checkmate", plies=40, bot_moves=20,
        fallbacks=FallbackCounts(no_rule=5),
    )]
    return compile_report(games, None, constitution=constitution)


def test_append_and_load_roundtrip(tmp_path):
    lb = tmp_path / "leaderboard.json"
    entry = entry_from_aggregate(
        aggregate_reports([_report()]), model="test/model-a", mode="single",
        cycles=1, seed=0, cfg=Config(), workdir=tmp_path,
    )
    append_entry(lb, entry)
    append_entry(lb, error_entry("test/model-b", "single", 1, 0, Config(), "boom"))

    entries = load_entries(lb)
    assert len(entries) == 2
    assert entries[0].model == "test/model-a"
    assert entries[0].rating == 800.0
    assert entries[0].words is not None and entries[0].words > 0
    assert entries[0].fallback_rate == 0.25
    assert entries[1].error == "boom"


def test_render_table_sorts_and_flags_failures(tmp_path):
    strong = LeaderboardEntry(
        timestamp="2026-08-29T00:00:00+00:00", model="strong", mode="single",
        rating=1200, quality_score=90, composite_score=300, efficiency=250,
        words=300, rules_total=10, fallback_rate=0.1,
    )
    weak = LeaderboardEntry(
        timestamp="2026-08-29T00:00:00+00:00", model="weak", mode="single",
        rating=600, quality_score=50, composite_score=50, efficiency=40,
        words=900, rules_total=30, fallback_rate=0.6,
    )
    failed = error_entry("broken", "single", 1, 0, Config(), "api error")
    table = render_table([weak, failed, strong])
    lines = table.splitlines()
    assert lines[2].startswith("strong")
    assert lines[3].startswith("weak")
    assert "FAILED: api error" in lines[4]


def test_render_table_empty():
    assert render_table([]) == "leaderboard is empty"


def _row(model, **kw):
    from chessbench.leaderboard import LeaderboardEntry
    base = dict(timestamp="2026-09-09T00:00:00+00:00", model=model, mode="single")
    base.update(kw)
    return LeaderboardEntry(**base)


def test_attach_probe_carries_the_weak_spot():
    from chessbench.leaderboard import attach_probe

    row = _row("m", composite_score=100.0)
    attach_probe(row, {"worst_class": "pawn endgame", "worst_loss": 62.4,
                       "mean_loss": 35.2, "accuracy": 0.641})
    assert row.probe_worst_class == "pawn endgame"
    assert row.probe_worst_acpl == 62
    assert row.probe_mean_acpl == 35
    assert row.probe_accuracy == 0.641


def test_score_is_the_headline_and_decides_the_order():
    from chessbench.leaderboard import render_table

    frugal = _row("frugal", score=18.2, rating=789.0, composite_score=193.0, words=144)
    verbose = _row("verbose", score=4.5, rating=1609.0, composite_score=413.0, words=559)
    lines = render_table([verbose, frugal]).splitlines()
    assert "SCORE" in lines[0]
    assert lines[2].startswith("frugal")


def test_an_unprobed_leaderboard_falls_back_to_the_old_composite():
    """Legacy rows have no score; ordering them all at zero would be useless."""
    from chessbench.leaderboard import render_table

    big = _row("big", composite_score=400.0)
    small = _row("small", composite_score=100.0)
    assert render_table([small, big]).splitlines()[2].startswith("big")


def test_the_table_shows_overall_accuracy_not_the_weak_class():
    """Per-class accuracy is directional at this sample size; overall reproduces."""
    from chessbench.leaderboard import attach_probe, render_table

    row = _row("m", composite_score=100.0)
    attach_probe(row, {"worst_class": "promotion near", "worst_accuracy": 0.36,
                       "worst_loss": 177.0, "mean_loss": 102.0, "accuracy": 0.50})
    table = render_table([row], "composite_score")
    assert "50%" in table
    assert "promotion near" not in table
    assert row.probe_worst_class == "promotion near"


def test_worst_class_sorts_the_other_way():
    """Composite is better high; centipawns lost are better low."""
    from chessbench.leaderboard import attach_probe, render_table

    strong = _row("strong", composite_score=400.0)
    frugal = _row("frugal", composite_score=190.0)
    attach_probe(strong, {"worst_class": "in check", "worst_loss": 84.0,
                          "mean_loss": 36.0, "accuracy": 0.64})
    attach_probe(frugal, {"worst_class": "pawn endgame", "worst_loss": 62.0,
                          "mean_loss": 35.0, "accuracy": 0.64})
    rows = [strong, frugal]
    by_composite = render_table(rows, "composite_score").splitlines()[2:]
    by_worst = render_table(rows, "probe_worst_acpl").splitlines()[2:]
    assert by_composite[0].startswith("strong")
    assert by_worst[0].startswith("frugal")


def test_unprobed_rows_sort_last_and_hide_the_columns():
    from chessbench.leaderboard import attach_probe, render_table

    probed = _row("probed", composite_score=10.0)
    attach_probe(probed, {"worst_class": "opening", "worst_loss": 50.0,
                          "mean_loss": 30.0, "accuracy": 0.5})
    plain = _row("plain", composite_score=999.0)
    lines = render_table([plain, probed], "probe_worst_acpl").splitlines()[2:]
    assert lines[0].startswith("probed")
    assert "worst class" not in render_table([plain], "composite_score")
