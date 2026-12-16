import random
import shutil
from pathlib import Path

import chess
import pytest

from chessbench.config import Config, OpponentCfg
from chessbench.schema import BuildReport, IgnoredRule
from chessbench.scoring.referee import (
    BotProcess, GreedyOpponent, RandomOpponent, evaluate_bot, play_game,
)
from chessbench.scoring.score import compile_report

REFERENCE_BOT = Path(__file__).parent.parent / "examples" / "reference_bot"


@pytest.fixture
def ref_workspace(tmp_path):
    shutil.copy(REFERENCE_BOT / "bot.py", tmp_path / "bot.py")
    return tmp_path


def _write_bot(tmp_path, body: str) -> Path:
    (tmp_path / "bot.py").write_text(body)
    return tmp_path


def test_reference_bot_answers_start_position(ref_workspace):
    with BotProcess(ref_workspace, move_timeout=10) as bot:
        uci, reason = bot.choose(chess.STARTING_FEN)
        assert reason is None
        assert chess.Move.from_uci(uci) in chess.Board().legal_moves


def test_none_bot_counts_no_rule_fallbacks(tmp_path):
    ws = _write_bot(tmp_path, "def choose_move(fen):\n    return None\n")
    with BotProcess(ws, move_timeout=10) as bot:
        game = play_game(bot, RandomOpponent(OpponentCfg("random", "random", 400)),
                         chess.WHITE, max_plies=40, rng=random.Random(1))
    assert game.bot_moves > 0
    assert game.fallbacks.no_rule == game.bot_moves


def test_illegal_bot_counts_illegal(tmp_path):
    ws = _write_bot(tmp_path, "def choose_move(fen):\n    return 'e2e5'\n")
    with BotProcess(ws, move_timeout=10) as bot:
        game = play_game(bot, RandomOpponent(OpponentCfg("random", "random", 400)),
                         chess.WHITE, max_plies=10, rng=random.Random(1))
    assert game.fallbacks.illegal == game.bot_moves


def test_crashing_bot_counts_errors(tmp_path):
    ws = _write_bot(tmp_path, "def choose_move(fen):\n    raise RuntimeError('boom')\n")
    with BotProcess(ws, move_timeout=10) as bot:
        game = play_game(bot, RandomOpponent(OpponentCfg("random", "random", 400)),
                         chess.WHITE, max_plies=10, rng=random.Random(1))
    assert game.fallbacks.error == game.bot_moves


def test_greedy_opponent_takes_hanging_queen():
    board = chess.Board("rnb1kbnr/pppp1ppp/8/4p2q/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 1")
    move = GreedyOpponent(OpponentCfg("greedy", "greedy", 800)).pick(board, random.Random(0))
    assert move.uci() == "f3h5" or board.is_capture(move)


def test_full_evaluation_without_stockfish(ref_workspace):
    cfg = Config(
        games_per_opponent=2,
        max_plies=120,
        opponents=[
            OpponentCfg("random", "random", 400),
            OpponentCfg("greedy", "greedy", 800),
        ],
    )
    games = evaluate_bot(ref_workspace, cfg, seed=7)
    assert len(games) == 4
    build_report = BuildReport(
        implemented=["a", "b", "c"], ignored=[IgnoredRule(rule="d", reason="undefined term")]
    )
    report = compile_report(games, build_report)
    assert report.bot_moves > 0
    assert 0 <= report.quality_score <= 100
    assert report.score_components["ignored_rules"] == 5.0  # 20 * 1/4
    # reference bot covers openings well; it should not be mostly random
    assert report.fallbacks.total() < report.bot_moves


def test_pure_random_bot_scoring(tmp_path):
    ws = _write_bot(tmp_path, "def choose_move(fen):\n    return None\n")
    cfg = Config(
        games_per_opponent=1,
        max_plies=60,
        opponents=[OpponentCfg("random", "random", 400)],
    )
    games = evaluate_bot(ws, cfg, seed=3)
    report = compile_report(games, None, constitution_parsed=False)
    assert report.score_components["fallback_no_rule"] == 40.0
    assert report.score_components["no_constitution"] == 50.0
    assert report.quality_score == 10.0
