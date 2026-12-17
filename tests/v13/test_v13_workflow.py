import copy
import json
from pathlib import Path

import chess
import httpx
import pytest

from chessbench.v13 import author, benchmark, cli, fixtures, guide
from chessbench.v13.baselines import baseline
from chessbench.v13.config import DEFAULTS
from chessbench.v13.provider import Gateway, plan_request, audit_usage
from chessbench.v13.records import read_sealed, seal, write_json


def provider_plan():
    return plan_request({"id": "test/model", "reasoning": None}, {"endpoints": [{
        "tag": "test/native", "status": 0, "max_completion_tokens": 32768,
        "supported_parameters": ["max_tokens"], "pricing": {"prompt": 0, "completion": 0}}]})


def response(raw=None, **extra):
    return {"choices": [{"message": {"content": raw or baseline("principles").model_dump_json()}, "finish_reason": "stop"}],
            "usage": {"completion_tokens": 100, "cost": .01}, **extra}


def fake_report(policy, completion=1, score=50):
    return {"score": {"value": score, "arena": .5, "conversion": .5, "tactics": .5, "completion": completion}, "games": [], "tasks": [], "arena": {}, "conversion": {}, "tactics": {},
            "execution": {"completion": completion, "rule_usage": {}}, "complexity": guide.complexity(policy),
            "policy_rules": [{"id": r.id} for r in policy.rules]}


def test_three_revisions_keep_feasible_incumbent_and_resume_without_post(tmp_path, monkeypatch):
    calls, candidates = [], []
    drafts = [baseline("reference"), baseline("principles"), baseline("first-legal")]
    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=response(drafts[len(calls) - 1].model_dump_json()))
    def evaluate(policy, out, settings, **kwargs):
        assert kwargs["split"] == "development"
        candidates.append(policy.name)
        # Raw quality is not allowed to conceal an unfinished procedure.
        return fake_report(policy, .3 if policy == drafts[1] else 1, {drafts[0].name: 70, drafts[1].name: 95, drafts[2].name: 20}[policy.name])
    monkeypatch.setattr(benchmark, "run", evaluate)
    monkeypatch.setattr(author, "AUTHOR_ROUNDS", 3)
    gateway = Gateway(httpx.Client(transport=httpx.MockTransport(handler)), api_key="test-secret")
    session = author.generate(provider_plan(), gateway, tmp_path)
    assert session["status"] == "valid" and session["selected_round"] == 1
    assert session["valid_drafts"] == 3 and session["chess_revisions"] == 2
    assert session["known_cost"] == pytest.approx(.03)
    assert session["accounting"] == "reported_within_limits"
    assert [c["max_tokens"] for c in calls] == [16384] * 3
    assert drafts[0].model_dump_json() == calls[2]["messages"][1]["content"]
    # Revisions see every scored draft, and the full text of a latest draft that was discarded.
    revision = calls[2]["messages"][2]["content"]
    assert '"round": 2' in revision and '"is_incumbent": false' in revision
    assert "Do not repeat it: " + drafts[1].model_dump_json(exclude_defaults=True) in revision
    assert "Do not repeat it" not in calls[1]["messages"][2]["content"]
    assert author.generate(provider_plan(), gateway, tmp_path) == session
    assert len(calls) == len(candidates) == 3


def test_format_repairs_have_separate_token_allowance_and_do_not_consume_round(tmp_path, monkeypatch):
    calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=response("not json" if len(calls) == 1 else None))
    monkeypatch.setattr(benchmark, "run", lambda p, *a, **k: fake_report(p))
    monkeypatch.setattr(author, "AUTHOR_ROUNDS", 3)
    gateway = Gateway(httpx.Client(transport=httpx.MockTransport(handler)), api_key="test-secret")
    result = author.generate(provider_plan(), gateway, tmp_path)
    assert result["valid_drafts"] == 3 and result["chess_revisions"] == 2
    assert [c["max_tokens"] for c in calls] == [16384, 8192, 16384, 16384]
    assert "FORMAT REPAIR ONLY" in calls[1]["messages"][-1]["content"]
    assert result["requested_tokens_ceiling"] == 8 * (16384 + 8192)


@pytest.mark.parametrize("mode,status,requests", [("invalid", "invalid_submission", 6), ("refusal", "provider_refusal", 1),
    ("http", "infrastructure_failure", 1), ("malformed", "infrastructure_failure", 1)])
def test_failures_are_distinct_and_bounded(tmp_path, monkeypatch, mode, status, requests):
    monkeypatch.setattr(author, "AUTHOR_ROUNDS", 3)
    calls = []
    def handler(request):
        calls.append(request)
        if mode == "http": return httpx.Response(404, json={"error": "unsupported controls"})
        if mode == "malformed": return httpx.Response(200, json={"choices": [None]})
        if mode == "refusal": return httpx.Response(200, json={"choices": [{"message": {"refusal": "blocked", "content": None}}]})
        return httpx.Response(200, json=response("not JSON"))
    gateway = Gateway(httpx.Client(transport=httpx.MockTransport(handler)), api_key="test-secret")
    result = author.generate(provider_plan(), gateway, tmp_path)
    assert result["status"] == status and len(calls) == requests
    assert result["constitution"] is None
    if mode in ("http", "refusal", "malformed"):
        assert result["unknown_cost_responses"] == 1
    assert author.generate(provider_plan(), gateway, tmp_path)["status"] == status
    assert len(calls) == requests


def test_final_fixtures_are_not_given_to_author():
    public = author.prompt()
    for task in fixtures.tasks("test"):
        assert task["fen"] not in public
        assert task["id"] not in public
    assert "weighted formulas" in public


def test_missing_numeric_reasoning_usage_cannot_verify_cap():
    assert audit_usage({"usage": {"completion_tokens": 100}}, 200, {"max_tokens": 50})["status"] == "unverified"
    assert audit_usage({"usage": "malformed"}, 200, None)["status"] == "unverified"


def test_scoring_requires_chess_results_completion_and_a_short_card():
    assert benchmark.score_components(1, 1, 1, 1, 800)["value"] == 100
    assert benchmark.score_components(1, 1, 1, 0, 800)["value"] == 0
    assert benchmark.score_components(1, 1, 1, 1, 1200)["value"] == pytest.approx(66.667)
    assert benchmark.score_components(0, 0, 0, 1, 100)["value"] == 0
    assert benchmark.game_summary([{"result": None, "cluster": "a", "termination": "unfinished"}])["score_bounds"] == [0, 1]


def test_only_completed_primary_calculations_count():
    turn = {"rule": "calculate", "status": "budget_stop", "calculation": {"completed_depth": 3, "requested_depth": 3, "extensions_completed": False}}
    assert benchmark.fully_completed(turn)
    turn["calculation"]["completed_depth"] = 2
    assert not benchmark.fully_completed(turn)
    assert not benchmark.fully_completed({"rule": None, "status": "selected"})


def test_default_suite_is_paired_disjoint_and_has_exact_legal_answers():
    fixtures.validate_splits()
    games = benchmark.game_specs("test", DEFAULTS)
    assert len(games) == 152 and len(fixtures.tasks("test")) == 32
    assert sum(g["kind"] == "conversion" for g in games) == 24
    for opponent in ("greedy", "principles", "reference", "defender"):
        rows = [g for g in games if g["opponent"] == opponent and g["kind"] == "arena"]
        assert len(rows) == 32
        assert sum(g["color"] == "white" for g in rows) == 16
        assert len({(tuple(g["opening"]), g["color"]) for g in rows}) == 32
        for a, b in zip(rows[::2], rows[1::2]):
            assert a["opening"] == b["opening"] and a["seed"] == b["seed"]
    for task in fixtures.tasks("test") + fixtures.tasks("development"):
        board = chess.Board(task["fen"])
        assert task["acceptable"] and all(chess.Move.from_uci(m) in board.legal_moves for m in task["acceptable"])


def test_benchmark_checkpoints_resume_and_tampering_is_rejected(tmp_path, monkeypatch):
    policy = baseline("first-legal")
    settings = DEFAULTS.model_copy(update={"max_plies": 2, "games_per_opponent": 2})
    report = benchmark.run(policy, tmp_path, settings)
    assert report["status"] == "complete" and len(report["games"]) == 32
    monkeypatch.setattr(benchmark, "play_game", lambda *a: pytest.fail("completed games must not be replayed"))
    assert benchmark.run(policy, tmp_path, settings) == report
    (tmp_path / "report.json").unlink()  # recover the aggregate from game checkpoints
    assert benchmark.run(policy, tmp_path, settings)["score"] == report["score"]
    saved = json.loads((tmp_path / "report.json").read_text())
    saved["score"]["value"] = 100
    (tmp_path / "report.json").write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="checksum"):
        benchmark.run(policy, tmp_path, settings)


def test_cli_defaults_pretty_and_global_or_local_json_flags(tmp_path, monkeypatch, capsys):
    calls = []
    def run(policy, out, settings, **kwargs):
        calls.append((policy.name, settings))
        return {"score": benchmark.score_components(.5, .5, .5, 1, 700)}
    monkeypatch.setattr(benchmark, "run", run)
    assert cli.main(["evaluate", "baseline:reference", "--out", str(tmp_path)]) == 0
    assert "Score /100" in capsys.readouterr().out
    assert len(calls) == 1  # reuse the explicitly evaluated reference
    assert calls[0][1] == DEFAULTS
    for flags in (["--json", "evaluate"], ["evaluate", "--json"]):
        assert cli.main([*flags, "baseline:reference", "--out", str(tmp_path)]) == 0
        assert json.loads(capsys.readouterr().out)["reference_score"] == 50
    assert cli.main(["compare", "--models", "baseline:reference", "baseline:principles", "--out", str(tmp_path), "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["results"]) == 2


def test_aliases_share_a_frozen_plan_and_cannot_duplicate_paid_calls(tmp_path, monkeypatch, capsys):
    plan = provider_plan()
    class FakeGateway:
        api_key = "test-secret"
        def preflight(self, target): return plan
        def close(self): pass
    monkeypatch.setattr(cli, "Gateway", FakeGateway)
    monkeypatch.setattr(author, "generate", lambda *a, **k: pytest.fail("must reject before a paid request"))
    assert cli.main(["compare", "model", "test/model", "--out", str(tmp_path)]) == 1
    assert "same model" in capsys.readouterr().err
    class Offline:
        def preflight(self, target): pytest.fail("cached plan needs no network")
    assert cli.prepared_plan("model", Offline(), tmp_path, cli.protocol_id(DEFAULTS)) == plan
    assert cli.prepared_plan("test/model", Offline(), tmp_path, cli.protocol_id(DEFAULTS)) == plan


def test_accounting_violation_retains_artifact_but_has_no_model_score(tmp_path, monkeypatch):
    session = {"status": "valid", "known_cost": .1, "unknown_cost_responses": 0, "accounting": "violated",
        "valid_drafts": 3, "chess_revisions": 2, "selected_round": 1, "constitution": baseline("principles").model_dump(), "fingerprint": "test"}
    monkeypatch.setattr(author, "generate", lambda *a, **k: session)
    monkeypatch.setattr(benchmark, "run", lambda *a, **k: {"score": {"value": 75}})
    row = cli.model_trial("test/model", None, tmp_path, DEFAULTS, 1, "test", provider_plan())
    assert row["score"] is None and row["artifact_score"] == 75 and row["status"] == "copied_baseline"
    session["constitution"]["rules"].pop()
    row = cli.model_trial("test/model", None, tmp_path / "own", DEFAULTS, 1, "test", provider_plan())
    assert row["score"] is None and row["artifact_score"] == 75 and row["status"] == "protocol_violation"


def test_a_failed_trial_is_reported_without_erasing_the_scored_ones(tmp_path, monkeypatch, capsys):
    class FakeGateway:
        api_key = "test-secret"
        def preflight(self, target): return provider_plan()
        def close(self): pass
    def trial(target, gateway, root, settings, number, identity, prepared=None):
        if number == 2: return {"model": "test/model", "trial": 2, "path": "p", "status": "infrastructure_failure", "score": None, "error": "outage"}
        return {"model": "test/model", "trial": number, "path": "p", "status": "complete", "score": 60 + number,
                "components": benchmark.score_components(.5, .5, .5, 1, 700)}
    monkeypatch.setattr(cli, "Gateway", FakeGateway)
    monkeypatch.setattr(cli, "model_trial", trial)
    monkeypatch.setattr(benchmark, "run", lambda *a, **k: {"score": {"value": 75}})
    assert cli.main(["compare", "test/model", "--out", str(tmp_path), "--json"]) == 1
    row = json.loads(capsys.readouterr().out)["results"][0]
    assert row["status"] == "partial" and row["trials"] == 3 and row["scored_trials"] == 2
    assert row["score"] == 62 and row["spread"] == pytest.approx(2 ** .5) and row["error"] == "outage"
