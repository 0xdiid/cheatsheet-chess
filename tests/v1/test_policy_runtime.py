import json
from pathlib import Path
import random

import chess
import pytest
from pydantic import ValidationError

from chessbench.v1.guide import render
from chessbench.v1.policy import Policy, Expr, load_policy
from chessbench.v1.runtime import Interpreter, Meter, BudgetStop

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "v1"


def policy(**rule):
    return Policy.model_validate({"format_version": 1, "name": "test", "rules": [{"id": "r", "name": "Rule", **rule}]})


def test_every_example_roundtrips_and_renders_deterministically():
    for path in EXAMPLES.glob("*.json"):
        p = load_policy(path)
        assert Policy.model_validate_json(p.model_dump_json()) == p
        assert render(p) == path.with_suffix(".md").read_text()


@pytest.mark.parametrize("expr", [
    {"op": "python", "value": "print('no')"},
    {"op": "var", "name": "unknown"},
    {"op": "number", "value": True},
    {"op": "number", "value": 1, "name": "unused"},
    {"op": "call", "name": "undefined"},
    {"op": "add", "args": [{"op": "bool", "value": True}, {"op": "number", "value": 1}]},
    {"op": "if", "args": [{"op": "bool", "value": True}, {"op": "number", "value": 1}, {"op": "bool", "value": False}]},
])
def test_rejects_unexecutable_or_untyped_expressions(expr):
    with pytest.raises(ValidationError):
        policy(prefer=expr)


def test_rejects_definition_cycles_even_when_unused():
    obj = policy().model_dump()
    obj["definitions"] = [{"id": "x", "term": "x", "returns": "number", "body": {"op": "call", "name": "x"}}]
    with pytest.raises(ValidationError, match="cyclic"):
        Policy.model_validate(obj)


def test_bounds_imagined_depth_through_definitions():
    expr = {"op": "number", "value": 0}
    for _ in range(4):
        expr = {"op": "after", "args": [{"op": "var", "name": "move"}, expr]}
    with pytest.raises(ValidationError, match="imagined"):
        policy(prefer=expr)


def test_no_hidden_chess_preferences_and_human_ties_are_preserved():
    board = chess.Board()
    result = Interpreter(policy(), budget=10000).decide(board)
    assert result.move == "a2a3"
    assert set(result.permitted_moves) == {m.uci() for m in board.legal_moves}
    assert result.status == "selected"
    assert result.effort["operations"]["legal_move"] == 22  # full rule prefix plus fallback piece's two moves
    assert result.effort["operations"]["comparison"] > 20


def test_explicit_material_values_determine_capture_choice():
    p = load_policy(EXAMPLES / "material.json")
    board = chess.Board("4k3/8/8/8/1q6/8/3n4/1R2K3 w - - 0 1")
    result = Interpreter(p, budget=10000).decide(board)
    assert result.move == "b1b4"


def test_rule_guards_fall_through():
    obj = policy(when={"op": "bool", "value": False}).model_dump()
    obj["rules"].append({"id": "second", "name": "Second"})
    result = Interpreter(Policy.model_validate(obj), 10000).decide(chess.Board())
    assert result.rule == "second"


def test_budget_is_reserved_before_operation_and_has_no_overrun_window():
    meter = Meter(10)
    meter.reserve(inspection=9)
    with pytest.raises(BudgetStop):
        meter.reserve(imagine=1, restore=1)
    assert meter.spent == 9
    assert "imagine" not in meter.counts


def test_discovery_charges_whole_inspected_piece_before_a_shortlist():
    p = policy(scan_limit=1, shortlist={"size": 1, "by": {"op": "number", "value": 0}})
    result = Interpreter(p, 10000).decide(chess.Board())
    assert result.effort["operations"]["legal_move"] == 4  # two pawn moves in each discovery, even though limit=1
    assert len(result.permitted_moves) == 1


def test_history_survives_and_resets_between_games():
    p = policy(prefer={"op": "repetitions"})
    board = chess.Board()
    for uci in ["g1f3", "g8f6", "f3g1", "f6g8"]:
        board.push_uci(uci)
    runner = Interpreter(p, 10000)
    repeated = runner.decide(board)
    fresh = runner.decide(chess.Board(board.fen()))
    assert next(t["result"] for t in repeated.trace if t.get("op") == "repetitions") == 2
    assert next(t["result"] for t in fresh.trace if t.get("op") == "repetitions") == 1
    assert len(board.move_stack) == 4


def test_imagined_board_is_restored_even_if_budget_runs_out():
    p = policy(prefer={"op": "after", "args": [{"op": "var", "name": "move"}, {"op": "sum_squares", "name": "s", "args": [{"op": "number", "value": 1}]}]})
    board = chess.Board()
    runner = Interpreter(p, 400)
    result = runner.decide(board)
    assert result.status == "budget_stop"
    assert runner.board.fen() == board.fen()
    assert not runner.board.move_stack


def test_partial_final_scoring_can_stop_with_a_completed_candidate():
    p = policy(prefer={"op": "after", "args": [{"op": "var", "name": "move"}, {"op": "number", "value": 1}]})
    result = Interpreter(p, 500).decide(chess.Board())
    assert result.status == "budget_stop"
    assert result.rule == "r"
    assert result.move in result.permitted_moves
    assert result.effort["spent"] <= 500


def test_legal_responses_and_exact_caps_on_varied_positions():
    rng, board = random.Random(3), chess.Board()
    policies = [load_policy(p) for p in EXAMPLES.glob("*.json")]
    for _ in range(14):
        for p in policies:
            for budget in (50, 500, 1500):
                result = Interpreter(p, budget).decide(board)
                assert result.effort["spent"] <= budget
                assert result.move is None or chess.Move.from_uci(result.move) in board.legal_moves
        board.push(rng.choice(list(board.legal_moves)))


def test_game_budget_exhaustion_returns_no_move_without_work():
    result = Interpreter(policy()).decide(chess.Board(), remaining_game_effort=0)
    assert result.status == "game_budget"
    assert result.effort["spent"] == 0
