import copy
import json
from pathlib import Path

import pytest

from chessbench.v1 import author, benchmark
from chessbench.v1.cli import main
from chessbench.v1.config import Settings, load_authoring_data
from chessbench.v1.datasets import Position, Suite, load_suite
from chessbench.v1.labels import LABEL_VERSION, regret, validate_labels
from chessbench.v1.policy import Policy
from chessbench.v1.records import digest, read_sealed, seal, write_json


def policy():
    return Policy.model_validate({"format_version": 1, "name": "fixture", "rules": [{"id": "r", "name": "Move"}]})


def frozen_labels(suite):
    score = {"cp": 0, "mate": None}
    return seal({"spec": {"label_version": LABEL_VERSION, "suite_sha256": digest(suite.model_dump())},
                 "positions": {p.id: {"moves": {m.uci(): {**score, **regret(score, score), "unstable": False}
                                               for m in p.board().legal_moves}, "random_accuracy": 1.0}
                               for p in suite.positions}})


def configuration(tmp_path, *, kind="synthetic", with_test=False):
    dev = Suite(split="development", source_kind=kind, positions=[Position(id="public", source_game="public-game")])
    write_json(tmp_path / "development.json", dev.model_dump())
    write_json(tmp_path / "development.labels.json", frozen_labels(dev))
    text = '''[v1]
games_per_opponent = 2
max_plies = 2
[[v1.opponents]]
name = "random"
kind = "random"
[authoring]
dev_suite = "development.json"
dev_labels = "development.labels.json"
'''
    if with_test:
        test = Suite(split="test", source_kind=kind, positions=[
            Position(id="sealed-position", source_game="sealed-game", moves=["d2d4"])])
        write_json(tmp_path / "test.json", test.model_dump())
        write_json(tmp_path / "test.labels.json", frozen_labels(test))
        text += 'test_suite = "test.json"\ntest_labels = "test.labels.json"\n'
    path = tmp_path / "config.toml"
    path.write_text(text)
    return path, dev


def provider(monkeypatch, *, invalid_first_trial=False):
    calls = []
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only-key")

    def post(url, **kwargs):
        calls.append(copy.deepcopy(kwargs["json"]))
        invalid = invalid_first_trial and len(calls) <= 3
        response = {"model": "resolved-fixture", "choices": [{"message": {
            "content": '{"invalid": true}' if invalid else policy().model_dump_json()}}],
            "usage": {"total_tokens": 20, "completion_tokens": 10}}

        class Response:
            def raise_for_status(self): pass
            def json(self): return response

        return Response()

    monkeypatch.setattr(author.httpx, "post", post)
    return calls


def test_python_author_defaults_use_three_measured_feedback_rounds(tmp_path):
    _, dev = configuration(tmp_path)
    calls = []

    def transport(request):
        calls.append(copy.deepcopy(request))
        return {"choices": [{"message": {"content": policy().model_dump_json()}}]}

    result = author.generate("test/model", Settings(), tmp_path / "author/session.json",
                             dev_suite=dev, dev_labels=frozen_labels(dev), transport=transport)
    assert result["mode"] == "development"
    assert result["cycles"] == len(calls) == 3
    assert all(r["max_tokens"] == 16384 for r in calls)
    assert all("development" in a["feedback"] for a in result["attempts"])
    assert "accuracy" in calls[1]["messages"][-1]["content"]
    assert "execution" in calls[1]["messages"][-1]["content"]


def test_short_compare_command_runs_one_trial_and_resumes(tmp_path, monkeypatch):
    config, _ = configuration(tmp_path)
    calls = provider(monkeypatch)
    out = tmp_path / "runs"
    command = ["--config", str(config), "compare", "--models", "test/a", "test/b", "--runs-dir", str(out)]
    assert main(command) == 0
    assert len(calls) == 6
    summary = read_sealed(out / "comparison.json")
    assert summary["protocol"]["cycles"] == 3
    assert summary["protocol"]["max_tokens_per_request"] == 16384
    assert summary["protocol"]["trials_per_model"] == 1
    assert not summary["models"]["test/a"]["rankable"]
    assert main(command) == 0
    assert len(calls) == 6
    assert main(command + ["--max-tokens", "8192"]) == 1
    assert len(calls) == 6
    rows = benchmark.leaderboard(out)["groups"][0]["rows"]
    assert len(rows) == 2
    assert all(not r["rankable"] and not r["publication_eligible"] for r in rows)


@pytest.mark.parametrize(("mode", "rounds"), [("single", 1), ("recursive", 3)])
def test_explicit_ablation_ignores_configured_development_data(tmp_path, monkeypatch, mode, rounds):
    config, _ = configuration(tmp_path)
    calls = provider(monkeypatch)
    assert main(["--config", str(config), "generate", "--model", "test/a", "--mode", mode,
                 "--out", str(tmp_path / "author/session.json")]) == 0
    assert len(calls) == rounds
    assert all(r["max_tokens"] == 16384 for r in calls)
    assert all("Available feedback" not in r["messages"][0]["content"] for r in calls)


def test_config_paths_work_outside_the_repository_and_generate_uses_defaults(tmp_path, monkeypatch):
    config, _ = configuration(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    calls = provider(monkeypatch)
    assert load_authoring_data(config)["dev_suite"] == tmp_path / "development.json"
    assert main(["--config", str(config), "generate", "--model", "test/a",
                 "--out", str(tmp_path / "author/session.json")]) == 0
    assert len(calls) == 3


@pytest.mark.parametrize("problem", ["few_trials", "synthetic", "missing_test", "bad_labels", "overlap"])
def test_invalid_publication_inputs_fail_before_any_request(tmp_path, monkeypatch, problem):
    config, dev = configuration(tmp_path, kind="synthetic" if problem == "synthetic" else "human",
                                with_test=problem != "missing_test")
    if problem == "bad_labels":
        write_json(tmp_path / "test.labels.json", {"invalid": True})
    if problem == "overlap":
        test = dev.model_copy(update={"split": "test"})
        write_json(tmp_path / "test.json", test.model_dump())
        write_json(tmp_path / "test.labels.json", frozen_labels(test))
    calls = provider(monkeypatch)
    command = ["--config", str(config), "compare", "--publication", "--models", "test/a",
               "--runs-dir", str(tmp_path / "runs")]
    if problem == "few_trials":
        command += ["-n", "4"]
    assert main(command) == 1
    assert not calls
    assert not (tmp_path / "runs").exists()


def test_publication_defaults_to_five_trials_and_averages_invalid_as_zero(tmp_path, monkeypatch):
    config, _ = configuration(tmp_path, kind="human", with_test=True)
    calls = provider(monkeypatch, invalid_first_trial=True)
    evaluate = benchmark.run
    evaluated = []

    def run(candidate, cfg, out, **kwargs):
        evaluated.append(cfg.seed)
        # Keep the real manifests/reports while making the aggregate's expected
        # score distinguish all-trial averaging from completed-only averaging.
        result = evaluate(candidate, cfg, out, **kwargs)
        result["strength"]["conservative_score"]["mean"] = .5
        result = seal(result)
        write_json(out / "report.json", result)
        return result

    monkeypatch.setattr(benchmark, "run", run)
    out = tmp_path / "runs"
    assert main(["--config", str(config), "compare", "--publication", "--models", "test/a",
                 "--runs-dir", str(out)]) == 1  # An invalid submission remains visible.
    assert len(calls) == 15
    assert evaluated == [1, 2, 3, 4]
    assert "sealed-position" not in json.dumps(calls)
    assert "sealed-game" not in json.dumps(calls)
    summary = read_sealed(out / "comparison.json")["models"]["test/a"]
    assert summary["requested"] == 5
    assert summary["complete"] == 4
    assert summary["invalid"] == 1
    assert summary["score_including_invalid"] == .4
    assert summary["score_interval"]["n"] == 5
    assert summary["publication_eligible"]
    write_json(out / "another-protocol/failure.json", {"status": "infrastructure_failure",
               "provenance": {"model": "test/a", "mode": "development", "comparison_fingerprint": "unrelated"}})
    row = benchmark.leaderboard(out)["groups"][0]["rows"][0]
    assert row["score"]["mean"] == .4
    assert row["completed_trials"] == 4
    assert row["trials"] == 5
    assert row["rankable"] and row["publication_eligible"]


def test_repository_default_feedback_is_frozen_and_synthetic():
    root = Path(__file__).resolve().parents[2]
    for config in (root / "chessbench.toml", root / "examples/v1-smoke.toml"):
        data = load_authoring_data(config)
        suite = load_suite(data["dev_suite"])
        assert suite.source_kind == "synthetic"
        validate_labels(suite, read_sealed(data["dev_labels"]))
        final = load_suite(data["test_suite"])
        assert final.split == "test" and final.source_kind == "synthetic"
        validate_labels(final, read_sealed(data["test_labels"]))
