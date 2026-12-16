import json
from pathlib import Path

import chess
import chess.pgn
import pytest

from chessbench.v1.benchmark import run, probe, leaderboard
from chessbench.v1.config import Settings, Opponent
from chessbench.v1.datasets import Position, Suite, check_splits, import_pgn
from chessbench.v1.labels import regret, validate_labels
from chessbench.v1.policy import Policy
from chessbench.v1.records import digest, interval


def fixture_policy():
    return Policy.model_validate({"format_version": 1, "name": "fixture", "rules": [{"id": "first", "name": "First move"}]})


def fixture_suite():
    return Suite(split="development", source_kind="synthetic", positions=[
        Position(id="p1", source_game="g1"),
        Position(id="p2", source_game="g2", moves=["e2e4", "e7e5"]),
    ])


def test_cp_loss_is_calculated_before_clipping():
    result = regret({"cp": 2500, "mate": None}, {"cp": 1200, "mate": None})
    assert result["raw_loss_cp"] == 1300
    assert result["loss_cp"] == 1000
    assert not result["acceptable"]


def test_mate_is_not_encoded_as_a_pawn_value():
    result = regret({"cp": None, "mate": 3}, {"cp": 2500, "mate": None})
    assert result["missed_forced_mate"]
    assert result["raw_loss_cp"] is None
    assert not result["acceptable"]
    assert regret({"cp": None, "mate": 3}, {"cp": None, "mate": 5})["acceptable"]


def test_duplicate_positions_rejected_but_multiple_tags_supported():
    p = Position(id="p1", source_game="g1", tags=["opening", "material"])
    assert len(Suite(split="development", source_kind="synthetic", positions=[p]).positions) == 1
    with pytest.raises(ValueError, match="duplicate"):
        Suite(split="development", source_kind="synthetic", positions=[p, p.model_copy(update={"id": "p2"})])


def test_splits_reject_same_source_game_even_with_different_positions():
    first = fixture_suite()
    second = Suite(split="test", source_kind="synthetic", positions=[Position(id="p3", source_game="g1", moves=["d2d4"])])
    with pytest.raises(ValueError, match="source games"):
        check_splits(first, second)


def test_grouped_interval_does_not_invent_precision_from_one_game():
    assert interval([("one", 1), ("one", 0)])["ci95"] is None
    assert interval([("one", 1), ("two", 0)])["clusters"] == 2


def test_unfinished_games_are_not_draws_and_resume_is_content_checked(tmp_path):
    cfg = Settings(games_per_opponent=2, max_plies=2, opponents=[Opponent(name="random", kind="random")])
    p = fixture_policy()
    report = run(p, cfg, tmp_path / "run")
    assert report["strength"]["draws"] == 0
    assert report["strength"]["truncated"] == 2
    assert report["strength"]["completed_score"]["mean"] is None
    assert report["strength"]["conservative_score"]["mean"] == 0
    assert report["strength"]["optimistic_score"]["mean"] == 1
    assert run(p, cfg, tmp_path / "run") == report
    with pytest.raises(ValueError, match="mismatch"):
        run(p, cfg.model_copy(update={"effort_budget": 1800}), tmp_path / "run")
    table = leaderboard(tmp_path)
    assert len(table["groups"]) == 1
    assert table["groups"][0]["rows"][0]["usability"] == "not_measured"


def test_rejects_overlong_guide_without_dropping_definitions(tmp_path):
    with pytest.raises(ValueError, match="nothing is trimmed"):
        run(fixture_policy(), Settings(word_budget=20), tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_label_checksums_and_suite_fingerprints_are_required():
    with pytest.raises(ValueError, match="checksum"):
        validate_labels(fixture_suite(), {"spec": {}, "positions": {}})


def test_probes_count_each_position_once():
    suite = fixture_suite()
    suite.positions[0].tags = ["opening", "second label"]
    result = probe(fixture_policy(), suite, Settings())
    assert result["positions"] == 2
    assert len(result["rows"]) == 2
    assert result["policy_sha256"] == digest(fixture_policy().model_dump())
    assert result["settings"]["effort_budget"] == 1500
    assert result["content_sha256"] == digest({k: v for k, v in result.items() if k != "content_sha256"})


def test_diagnostic_probe_cannot_bypass_guide_eligibility():
    with pytest.raises(ValueError, match="word budget"):
        probe(fixture_policy(), fixture_suite(), Settings(word_budget=20))


def test_pgn_import_splits_by_game_and_preserves_history(tmp_path):
    import random
    rng = random.Random(4)
    pgn = tmp_path / "corpus.pgn"
    records = []
    for _ in range(12):
        board, game = chess.Board(), chess.pgn.Game()
        node = game
        for _ in range(16):
            if board.is_game_over():
                break
            move = rng.choice(list(board.legal_moves))
            node = node.add_variation(move)
            board.push(move)
        records.append(str(game))
    pgn.write_text("\n\n".join(records))
    suites = import_pgn(pgn, tmp_path / "split", per_game=2, min_ply=4, source_kind="synthetic", test_fraction=.5)
    check_splits(suites["development"], suites["test"])
    assert all(len(p.moves) >= 4 for s in suites.values() for p in s.positions)
    assert all(len(p.board().move_stack) == len(p.moves) for s in suites.values() for p in s.positions)
