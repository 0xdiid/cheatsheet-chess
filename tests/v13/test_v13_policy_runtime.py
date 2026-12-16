import copy
import random

import chess
import pytest

from chessbench.v13.baselines import baseline, order
from chessbench.v13.config import DEFAULTS
from chessbench.v13.guide import EXAMPLES, playing_card, build
from chessbench.v13.policy import Constitution
from chessbench.v13.runtime import Interpreter, Meter
from chessbench.v13.vocabulary import CATALOG, Facts, VALUES
from chessbench.v13.chessrules import outcome


def policy(**rule):
    return Constitution.model_validate({"name": "test", "rules": [{"id": "r", "name": "Choose", **rule}]})


def facts(fen):
    board = chess.Board(fen)
    assert board.is_valid()
    return Facts(board, board.turn, Meter(200000, 4096))


@pytest.mark.parametrize("bad", [
    {"candidates": {"order": [{"concept": "stockfish_eval"}]}},
    {"when": {"concept": "fork"}},
    {"when": {"concept": "material"}},
    {"when": {"concept": "in_check", "value": 1}},
    {"when": {"concept": "in_check", "all": [{"concept": "ahead"}]}},
    {"choose": "first", "candidates": {"order": [{"concept": "capture_value"}]}},
    {"calculation": "missing"},
    {"candidates": {"order": [{"concept": "material", "weight": 100}]}},
])
def test_schema_rejects_ambiguous_or_hidden_semantics(bad):
    with pytest.raises(ValueError): policy(**bad)


def test_custom_definitions_are_typed_and_acyclic():
    base = {"name": "test", "definitions": [{"id": "x", "name": "x", "condition": {"concept": "x"}}],
            "rules": [{"id": "r", "name": "r"}]}
    with pytest.raises(ValueError, match="cyclic"): Constitution.model_validate(base)
    base["definitions"][0]["condition"] = {"concept": "fork"}
    base["rules"][0]["when"] = {"concept": "x"}
    with pytest.raises(ValueError, match="candidate move"): Constitution.model_validate(base)
    base["definitions"][0]["id"] = "safe"
    with pytest.raises(ValueError, match="replace"): Constitution.model_validate(base)


def test_replies_cannot_exclude_legal_defences():
    data = baseline().model_dump()
    data["calculations"][0]["replies"]["source"] = "captures"
    with pytest.raises(ValueError, match="every legal move"): Constitution.model_validate(data)


def test_fork_pattern_and_safety_are_distinct():
    move = chess.Move.from_uci("h6f7")
    safe = facts(EXAMPLES[0]["fen"])
    unsafe = facts(EXAMPLES[1]["fen"])
    assert safe.feature("fork", move) and safe.feature("safe", move)
    assert unsafe.feature("fork", move) and not unsafe.feature("safe", move)
    assert unsafe.feature("allows_capture", move)
    assert safe.feature("fork_value", move) == 9


def test_absolute_pin_and_stalemate_examples_match_the_text():
    f = facts(EXAMPLES[2]["fen"])
    assert f.feature("pin", chess.Move.from_uci(EXAMPLES[2]["move"]))
    f = facts(EXAMPLES[4]["fen"])
    move = chess.Move.from_uci(EXAMPLES[4]["move"])
    assert f.feature("gives_stalemate", move)
    assert not f.feature("gives_mate", move)


def test_safety_handles_en_passant_capture_of_moved_pawn():
    f = facts("6k1/8/8/8/4p3/8/5P2/6K1 w - - 0 1")
    move = chess.Move.from_uci("f2f4")
    assert f.feature("allows_capture", move)
    assert not f.feature("safe", move)


def test_every_shared_concept_has_executable_typed_semantics():
    f = facts(chess.STARTING_FEN)
    move = chess.Move.from_uci("g1f3")
    for name, item in CATALOG.items():
        result = f.feature(name, move if item["context"] == "move" else None)
        assert type(result) is (bool if item["type"] == "bool" else int), name


@pytest.mark.parametrize("fen,moves", [
    (chess.STARTING_FEN, "e2e4 d7d5 e4d5 d8d5"),
    ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2", "e5d6"),
    ("k6r/6P1/5K2/8/8/8/8/8 w - - 0 1", "g7h8q"),
])
def test_incremental_material_matches_board_count_and_perspectives(fen, moves):
    f = facts(fen)
    for uci in moves.split():
        f = f.child(chess.Move.from_uci(uci))
        for color in (chess.WHITE, chess.BLACK):
            expected = sum(VALUES[p.piece_type] * (1 if p.color == color else -1) for p in f.board.piece_map().values())
            assert f.view(color).feature("material") == expected


def test_recognition_is_reused_but_lookup_is_charged():
    f = facts(chess.STARTING_FEN)
    move = chess.Move.from_uci("g1f3")
    f.feature("safe", move)
    before, positions = f.meter.spent, f.meter.positions
    f.feature("safe", move)
    assert f.meter.spent == before + 1
    assert f.meter.positions == positions
    assert f.child(move).view(chess.BLACK).board == f.child(move).board
    assert f.meter.positions == positions


def test_counterchecking_evasion_is_permitted():
    b = chess.Board("4r3/8/8/7k/8/8/8/4KB2 w - - 0 1")
    assert b.is_valid() and b.is_check()
    p = policy(when={"concept": "in_check"}, candidates={"order": order("gives_check")})
    d = Interpreter(p).decide(b)
    assert d.move == "f1e2"


def tactical_policy(depth=2, positions=96):
    return Constitution.model_validate({"name": "Look before taking", "calculations": [{"id": "verify", "name": "Check replies",
        "depth": depth, "max_depth": depth, "positions": positions, "width": 2, "reply_width": 2,
        "extend_on": [], "replies": {"order": order("capture_value")}, "evaluate": order("material")}],
        "rules": [{"id": "r", "name": "Verify before committing", "choose": "calculate", "calculation": "verify",
                   "candidates": {"order": order("capture_value")}}]})


def test_adversarial_reply_rejects_poisoned_capture_and_restores_board():
    b = chess.Board("r7/p6k/8/8/8/8/8/Q6K w - - 0 1")
    original = b.fen()
    greedy = Interpreter(policy(candidates={"order": order("capture_value")})).decide(b)
    searched = Interpreter(tactical_policy()).decide(b)
    assert greedy.move == "a1a7"
    assert searched.move != greedy.move
    assert searched.calculation["completed_depth"] == 2
    assert b.fen() == original and not b.move_stack


def test_interrupted_deeper_pass_preserves_completed_comparison():
    b = chess.Board("r7/p6k/8/8/8/8/8/Q6K w - - 0 1")
    d = Interpreter(tactical_policy(depth=3, positions=8)).decide(b)
    assert d.calculation["completed_depth"] == 2
    assert d.calculation["stop"] == "calculation_positions"
    assert d.move != "a1a7"
    assert d.status == "selected"


def test_mate_is_found_beyond_the_old_forty_move_prefix():
    b = chess.Board("1B4k1/8/7Q/8/3N3R/B7/3PPPPP/4KBNR w K - 5 52")
    mates = []
    ordered = sorted(b.legal_moves, key=lambda m: m.uci())
    for m in ordered:
        b.push(m)
        if b.is_checkmate(): mates.append(m.uci())
        b.pop()
    assert mates and all(ordered.index(chess.Move.from_uci(m)) >= 40 for m in mates)
    d = Interpreter(baseline()).decide(b)
    assert d.move in mates
    assert d.status == "selected"


def test_budget_never_exceeds_cap_and_returns_a_legal_fallback():
    d = Interpreter(baseline(), DEFAULTS.model_copy(update={"work_per_move": 200})).decide(chess.Board())
    assert d.effort["spent"] <= 200
    assert d.status == "budget_stop"
    assert chess.Move.from_uci(d.move) in chess.Board().legal_moves


def test_could_claim_next_move_does_not_end_current_position():
    b = chess.Board()
    for uci in "g1f3 g8f6 f3g1 f6g8 g1f3 g8f6 f3g1".split(): b.push_uci(uci)
    assert b.can_claim_threefold_repetition() and not b.is_repetition(3)
    assert outcome(b) is None
    b.push_uci("f6g8")
    assert outcome(b).termination == chess.Termination.THREEFOLD_REPETITION


def test_guides_share_semantics_and_exclude_accounting_from_playing_card(tmp_path):
    p = baseline()
    build(p, tmp_path)
    card = (tmp_path / "guide.md").read_text()
    assert "Tariff" not in card and "Tariff" in (tmp_path / "execution.md").read_text()
    assert "unexamined" in card.lower()
    assert "worst result" in card
    assert "unsafe-fork.svg" in (tmp_path / "learning.md").read_text()
    reordered = Constitution.model_validate(dict(reversed(list(p.model_dump().items()))))
    assert playing_card(p) == playing_card(reordered)


def test_outpost_does_not_count_the_moving_pawn_as_its_own_defender():
    board = chess.Board('7k/8/8/3n4/2P5/8/8/1K6 w - - 0 1')
    facts = Facts(board, board.turn, Meter(60000, 1024))
    move = chess.Move.from_uci('c4d5')
    assert move in board.legal_moves
    assert facts.feature('outpost', move) is False
