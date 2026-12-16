import copy
import json

import chess
import pytest

from chessbench.v1 import author, benchmark, development, records, terminal
from chessbench.v1.cli import main
from chessbench.v1.config import Opponent, Settings
from chessbench.v1.datasets import Position, Suite
from chessbench.v1.guide import expression, render, complexity
from chessbench.v1.labels import LABEL_VERSION, regret
from chessbench.v1.policy import Expr, Policy
from chessbench.v1.runtime import Interpreter


MOVE = {"op": "var", "name": "move"}


def policy(name="fixture", **rule):
    return Policy.model_validate({"format_version": 1, "name": name,
                                  "rules": [{"id": "first", "name": "First", **rule}]})


def response(candidate=None, *, finish="stop", content=None, **extra):
    return {"choices": [{"finish_reason": finish, "message": {
        "content": candidate.model_dump_json() if candidate else content}}], **extra}


def labelled_suite():
    suite = Suite(split="development", source_kind="synthetic", positions=[Position(id="start", source_game="start")])
    score = {"cp": 0, "mate": None}
    lab = records.seal({"spec": {"label_version": LABEL_VERSION, "suite_sha256": records.digest(suite.model_dump())},
                        "positions": {"start": {"moves": {m.uci(): {**score, **regret(score, score), "unstable": False}
                                                           for m in chess.Board().legal_moves}, "random_accuracy": 1.0}}})
    return suite, lab


@pytest.mark.parametrize(("fen", "op", "expected", "uci"), [
    ("4k3/8/8/8/1q6/8/8/1R2K3 w - - 0 1", "captured", "queen", "b1b4"),
    ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "captured", "pawn", "e5d6"),
    ("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "castles", True, "e1g1"),
    ("4k3/8/8/8/1q6/8/8/1R2K3 w - - 0 1", "capture", True, "b1b4"),
])
def test_move_facts_survive_after_and_definition_calls(fen, op, expected, uci):
    obj = policy().model_dump()
    obj["rules"][0].update(select="first", scan_limit=218, where={"op": "after", "args": [MOVE,
        {"op": "eq", "args": [{"op": "call", "name": "fact", "args": [MOVE]},
                                 {"op": "bool" if type(expected) is bool else "piece", "value": expected}]}]})
    # Define first, before asking the validator to resolve the call.
    obj["definitions"] = [{"id": "fact", "term": "Move fact", "returns": "bool" if type(expected) is bool else "piece",
                           "parameters": [{"name": "m", "type": "move"}],
                           "body": {"op": op, "args": [{"op": "var", "name": "m"}]}}]
    board = chess.Board(fen)
    result = Interpreter(Policy.model_validate(obj), 10000).decide(board)
    assert result.status == "selected" and result.move == uci
    assert board.fen() == chess.Board(fen).fen()


def test_invalid_imagined_context_reports_expression_bindings_and_restores_board():
    p = policy(prefer={"op": "after", "args": [MOVE, {"op": "after", "args": [MOVE, {"op": "number", "value": 1}]}]})
    runner = Interpreter(p, 10000)
    result = runner.decide(chess.Board())
    assert result.status == "invalid_procedure"
    diagnostic = next(t for t in result.trace if t["event"] == "error")
    assert diagnostic["expression"]["op"] == "after"
    assert diagnostic["bindings"]["move"] == "a2a3" and diagnostic["depth"] == 1
    assert diagnostic["fen"] != chess.STARTING_FEN
    assert runner.board.fen() == chess.STARTING_FEN


def test_after_board_queries_still_see_successor_while_move_facts_see_origin():
    p = policy(source="captures", select="first", where={"op": "after", "args": [MOVE,
        {"op": "and", "args": [
            {"op": "eq", "args": [{"op": "captured", "args": [MOVE]}, {"op": "piece", "value": "queen"}]},
            {"op": "eq", "args": [{"op": "piece_at", "args": [{"op": "from", "args": [MOVE]}]}, {"op": "piece", "value": "none"}]}]}]})
    result = Interpreter(p, 10000).decide(chess.Board("4k3/8/8/8/1q6/8/8/1R2K3 w - - 0 1"))
    assert result.move == "b1b4" and result.status == "selected"


def test_nested_conditionals_have_explicit_operand_boundaries_and_settings_in_guide():
    expr = Expr.model_validate({"op": "add", "args": [
        {"op": "if", "args": [{"op": "bool", "value": True}, {"op": "number", "value": 12}, {"op": "number", "value": 0}]},
        {"op": "number", "value": 3}]})
    assert expression(expr) == "([if yes, use 12; otherwise use 0] + 3)"
    cfg = Settings(effort_budget=73, game_effort_budget=991, max_memory=19)
    guide = render(policy(), cfg)
    assert "73 work units per turn" in guide and "991 units per game" in guide and "19 live memory slots" in guide
    assert "attack=6" in guide and "discovery position" in guide
    assert complexity(policy(), cfg)["guide_words"] == len(guide.split())
    assert "no cumulative game-work cap" in render(policy())


def test_optional_game_cap_retains_accounting_and_explicit_forfeits():
    cfg = Settings(max_plies=12)
    opponent = benchmark.make_v1_opponent(Opponent(name="random", kind="random"))
    try:
        uncapped = benchmark.play_game(policy(), opponent, cfg, color=True, seed=0, cluster="a")
        capped = benchmark.play_game(policy(), opponent, cfg.model_copy(update={"game_effort_budget": 10}), color=True, seed=0, cluster="a")
    finally:
        opponent.close()
    assert uncapped["termination"] == "truncated"
    assert uncapped["game_effort_spent"] == sum(t["effort"]["spent"] for t in uncapped["policy_turns"])
    assert capped["termination"].startswith("policy_") and capped["game_effort_spent"] <= 10


def test_guide_is_stable_across_json_key_order_and_scopes_imagined_operands():
    values = {"none": 0, "pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9, "king": 0}
    p = policy(prefer={"op": "after", "args": [MOVE, {"op": "lookup", "args": [{"op": "captured", "args": [MOVE]}], "values": values}]})
    cfg = Settings()
    roundtrip_policy = Policy.model_validate_json(json.dumps(p.model_dump(), sort_keys=True))
    roundtrip_settings = Settings.model_validate_json(json.dumps(cfg.model_dump(), sort_keys=True))
    assert render(p, cfg) == render(roundtrip_policy, roundtrip_settings)
    assert "[imagine move; evaluate [value" in render(p, cfg)
    assert "in that position; then restore]" in render(p, cfg)


def test_rule_activity_exposes_shadowed_rules_and_fallback():
    obj = policy(select="first", scan_limit=1).model_dump()
    obj["rules"].append({"id": "unused", "name": "Never reached"})
    p = Policy.model_validate(obj)
    selected = Interpreter(p).decide(chess.Board()).to_dict()
    fallback = Interpreter(p, 20).decide(chess.Board()).to_dict()
    activity = benchmark.rule_activity([selected, fallback], p)
    assert activity["rules"]["unused"] == {"visited": 0, "guard_passed": 0, "selected": 0, "interrupted": 0}
    assert activity["rules"]["first"]["selected"] == 1
    assert activity["never_selected"] == ["unused"]
    assert activity["fallback_turns"] == 1


def test_equal_cluster_means_do_not_produce_zero_width_confidence_interval():
    result = records.interval([("pair1", .5), ("pair1", 1), ("pair2", 1), ("pair2", .5)])
    assert result["mean"] == .75 and result["ci95"] is None
    assert "degenerate" in result["ci_note"]


def test_provider_refusal_stops_without_repair_or_chess_score(tmp_path):
    calls = []
    def transport(request):
        calls.append(request)
        return {"choices": [{"finish_reason": "content_filter", "message": {"content": None, "refusal": "Not available for this task"}}]}
    session = author.generate("test/model", Settings(), tmp_path / "a/session.json", mode="recursive", transport=transport)
    assert len(calls) == 1 and session["status"] == "provider_refusal"
    assert session["constitution"] is None
    assert session["attempts"][0]["usage_audit"]["reported_cost"] is None
    assert "Not available" in session["attempts"][0]["feedback"]["validation_error"]


def test_truncated_json_is_classified_before_parsing_then_repaired(tmp_path):
    calls = []
    def transport(request):
        calls.append(copy.deepcopy(request))
        return response(policy(), finish="length" if len(calls) == 1 else "stop")
    session = author.generate("test/model", Settings(), tmp_path / "a/session.json", mode="recursive", cycles=2, transport=transport)
    assert session["attempts"][0]["outcome"] == "output_truncated"
    assert session["selected_cycle"] == 2 and session["status"] == "valid"
    assert all(r["reasoning"] == {"effort": "low"} and r["provider"]["require_parameters"] for r in calls)


def test_reasoning_budget_has_output_headroom_and_usage_anomalies_are_visible(tmp_path):
    with pytest.raises(ValueError, match="leave at least 4096"):
        author.reasoning_options(budget=15000)
    session = author.generate("test/model", Settings(), tmp_path / "a/session.json", mode="single", reasoning_max_tokens=4096,
                              transport=lambda r: response(policy(), usage={"completion_tokens": 17000,
                                  "completion_tokens_details": {"reasoning_tokens": 16000}}))
    assert session["reasoning"] == {"max_tokens": 4096}
    assert session["protocol_compliant"] is False
    assert len(session["attempts"][0]["usage_audit"]["accounting_anomalies"]) == 2


def test_runtime_invalid_candidate_cannot_survive_failed_refinement(tmp_path):
    bad = policy(prefer={"op": "after", "args": [MOVE, {"op": "after", "args": [MOVE, {"op": "number", "value": 0}]}]})
    calls = []
    def transport(request):
        calls.append(copy.deepcopy(request))
        return response(bad) if len(calls) == 1 else response(content="not JSON")
    session = author.generate("test/model", Settings(), tmp_path / "a/session.json", mode="recursive", cycles=2, transport=transport)
    assert session["status"] == "invalid_submission" and session["constitution"] is None
    assert [a["outcome"] for a in session["attempts"]] == ["runtime_invalid", "parse_error"]
    assert "discovery position" in calls[1]["messages"][-1]["content"]
    assert "bindings" in calls[1]["messages"][-1]["content"]


def test_development_keeps_best_incumbent_and_saves_game_diagnostics(tmp_path, monkeypatch):
    dev, lab = labelled_suite()
    real_probe = author.probe
    def probe(candidate, *args, **kwargs):
        result = real_probe(candidate, *args, **kwargs)
        result["accuracy"]["mean"] = {"one": .2, "two": .8, "three": .3}[candidate.name]
        return records.seal(result)
    monkeypatch.setattr(author, "probe", probe)
    candidates = iter([policy("one"), policy("two"), policy("three")])
    cfg = Settings(max_plies=2)
    session = author.generate("test/model", cfg, tmp_path / "a/session.json", dev_suite=dev, dev_labels=lab,
                              transport=lambda r: response(next(candidates)))
    assert session["selected_cycle"] == 2 and session["constitution"]["name"] == "two"
    assert all("games" in a["feedback"] for a in session["attempts"])
    assert records.read_sealed(tmp_path / "a/games-03.json")["summary"]["conversion"]["games"] == 4
    assert records.read_sealed(tmp_path / "a/development-03.json")["accuracy"]["mean"] == .3
    assert author.generate("test/model", cfg, tmp_path / "a/session.json", dev_suite=dev, dev_labels=lab,
                           transport=lambda _: pytest.fail("resume made another request")) == session


def test_source_drift_preserves_paid_response_and_aborts_comparison(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text("[v1]\nmax_plies = 2\n")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs["json"])
        monkeypatch.setattr(records, "source_hash", lambda: "changed")
        class Response:
            def raise_for_status(self): pass
            def json(self): return response(policy())
        return Response()
    monkeypatch.setattr(author.httpx, "post", post)
    out = tmp_path / "runs"
    assert main(["--config", str(config), "compare", "--mode", "single", "--models", "test/a", "test/b", "--runs-dir", str(out)]) == 1
    assert len(calls) == 1
    assert (out / "test--a--single/trial-01/author/response-01.json").exists()
    assert not (out / "comparison.json").exists()


def test_public_games_are_fixed_valid_and_include_both_colors_and_conversion():
    protocol = development.public_protocol()
    assert len(protocol["scenarios"]) == 8
    for task in protocol["positions"] + protocol["scenarios"]:
        assert chess.Board(task["fen"]).is_valid()
        assert not chess.Board(task["fen"]).is_game_over()
    assert {t["color"] for t in protocol["scenarios"] if t["kind"] == "conversion"} == {"white", "black"}
    checks = development.execution_checks(policy(), Settings())
    assert checks[0]["mate_in_one_moves"] and checks[0]["missed_mate_in_one"]


def test_pretty_output_distinguishes_refusal_from_invalid():
    result = terminal.comparison({"models": {"test/refused": {"provider_refusals": 1, "requested": 1}}})
    assert "Refused" in result and "no chess score" in result


def test_cli_refusals_have_no_score_and_do_not_play_games(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text('[v1]\nmax_plies = 2\n[[v1.opponents]]\nname = "random"\nkind = "random"\n')
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    calls = []
    def post(*args, **kwargs):
        calls.append(kwargs["json"])
        class Response:
            def raise_for_status(self): pass
            def json(self): return response(finish="content_filter")
        return Response()
    monkeypatch.setattr(author.httpx, "post", post)
    monkeypatch.setattr(benchmark, "run", lambda *a, **k: pytest.fail("refusal was evaluated as a policy"))
    out = tmp_path / "run"
    assert main(["--config", str(config), "compare", "--mode", "recursive", "--models", "test/a", "--runs-dir", str(out)]) == 1
    summary = records.read_sealed(out / "comparison.json")
    assert len(calls) == 1
    row = summary["models"]["test/a"]
    assert row["provider_refusals"] == 1 and row["invalid"] == 0
    assert row["score_including_invalid"] is None and summary["attempts"][0]["score"] is None


def test_missing_usage_is_unknown_not_verified_budget_compliance(tmp_path):
    result = author.generate("test/a", Settings(), tmp_path / "a/session.json", mode="single", transport=lambda _: response(policy()))
    assert result["status"] == "valid" and result["protocol_compliant"] is None
    assert result["attempts"][0]["usage_audit"]["token_budget_status"] == "unverified"


def test_test_suite_cannot_overlap_public_execution_fixture(tmp_path, monkeypatch):
    task = development.public_protocol()["positions"][0]
    test = Suite(split="test", source_kind="synthetic", positions=[Position(id="t", source_game="g", initial_fen=task["fen"])])
    records.write_json(tmp_path / "test.json", test.model_dump())
    config = tmp_path / "config.toml"
    config.write_text("")
    # The overlap check follows frozen-label validation; isolate that validation here.
    records.write_json(tmp_path / "labels.json", {"content_sha256": "fixture"})
    monkeypatch.setattr("chessbench.v1.cli.labels.validate_labels", lambda *args: None)
    monkeypatch.setattr(author, "generate", lambda *a, **k: pytest.fail("test data was exposed"))
    out = tmp_path / "out"
    assert main(["--config", str(config), "compare", "--models", "test/a", "--mode", "single",
                 "--suite", str(tmp_path / "test.json"), "--labels", str(tmp_path / "labels.json"), "--runs-dir", str(out)]) == 1
    assert not out.exists()


def test_pilot_guides_match_their_frozen_config_and_solve_public_mate():
    from pathlib import Path
    from chessbench.v1.policy import load_policy
    root = Path(__file__).resolve().parents[2] / "examples/pilot"
    manifest = records.read_sealed(root / "candidates.json")
    cfg = Settings.model_validate(manifest["settings"])
    for entry in manifest["candidates"]:
        p = load_policy(root / entry["candidate"])
        assert records.digest(p.model_dump()) == entry["policy_sha256"]
        assert render(p, cfg) == (root / entry["guide"]).read_text()
        assert complexity(p, cfg)["guide_words"] <= cfg.word_budget
        checks = development.execution_checks(p, cfg)
        assert all(r["status"] != "invalid_procedure" for r in checks)
        if entry["candidate"] != "material_control.json":
            assert not checks[0]["missed_mate_in_one"]


def test_study_retains_accounting_difficulties_and_actual_procedure_errors(tmp_path):
    from chessbench.v1.study import Participant, Responses, prepare, analyse
    dev, _ = labelled_suite()
    people = [Participant(id=f"p{i}", stratum="casual") for i in range(3)]
    manifest = prepare(policy(), dev, people, Settings(), tmp_path / "study")
    assignment = json.loads((tmp_path / "study/private/assignments.json").read_text())
    person = next(p for p, arm in assignment.items() if arm == "constitution")
    key = json.loads((tmp_path / "study/private/answer-key.json").read_text())["start"]
    observations = Responses.model_validate({"study_fingerprint": manifest["fingerprint"], "observation_kind": "synthetic",
        "positions": [{"participant": person, "position": "start", "move": key["permitted_moves"][0], "seconds": 45.0,
                       "procedure_verified": False, "procedure_errors": ["Skipped discovery ordering"],
                       "accounting_difficulties": "Could not track memory releases", "lookups": 4}]})
    result = analyse(tmp_path / "study", observations)
    row = result["positions"]["constitution"]
    assert row["procedure_error_count"] == row["accounting_difficulty_count"] == 1
    assert row["verified_executions"] == 0 and row["guide_lookups"] == 4
    assert result["usability_status"] == "not_measured"
