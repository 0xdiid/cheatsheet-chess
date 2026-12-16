import json
from pathlib import Path

from chessbench.schema import Constitution, FallbackCounts, GameRecord
from chessbench.scoring.score import compile_report

SAMPLE = Path(__file__).parent.parent / "examples" / "sample_constitution.json"


def _constitution():
    return Constitution.model_validate(json.loads(SAMPLE.read_text()))


def _game(result=1.0, opponent_elo=400.0, bot_moves=20, no_rule=0):
    return GameRecord(
        opponent="x", opponent_elo=opponent_elo, bot_color="white", result=result,
        termination="checkmate", plies=bot_moves * 2, bot_moves=bot_moves,
        fallbacks=FallbackCounts(no_rule=no_rule),
    )


def test_length_metrics():
    m = _constitution().length_metrics()
    assert m.definitions == 7
    assert m.rules_top_level == 6
    assert m.rules_total == 10
    assert m.conditions == 4
    assert m.words > 100
    assert m.chars > m.words


def test_composite_present_with_constitution():
    games = [_game(result=0.5, opponent_elo=800.0)]
    report = compile_report(games, None, constitution=_constitution())
    assert report.length is not None
    assert report.efficiency > 0
    assert report.composite_score > 0


def test_composite_zero_without_constitution():
    games = [_game(result=0.5, opponent_elo=800.0)]
    report = compile_report(games, None, constitution=None)
    assert report.length is None
    assert report.efficiency == 0.0
    assert report.composite_score == 0.0


def test_longer_constitution_scores_lower_composite():
    short = _constitution()
    long = _constitution()
    for d in long.definitions:
        d.definition = d.definition + " extra filler text" * 30
    games = [_game(result=0.5, opponent_elo=800.0)]
    short_report = compile_report(games, None, constitution=short)
    long_report = compile_report(games, None, constitution=long)
    assert short_report.rating == long_report.rating
    assert long_report.composite_score < short_report.composite_score
    assert long_report.efficiency < short_report.efficiency


def test_baseline_rating_gives_zero_composite():
    # all losses against the 400 anchor: rating clamps to the floor, skill = 0
    games = [_game(result=0.0, opponent_elo=400.0)]
    report = compile_report(games, None, constitution=_constitution())
    assert report.composite_score == 0.0
