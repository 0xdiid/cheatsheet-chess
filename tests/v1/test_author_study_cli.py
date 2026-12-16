import json

import pytest

from chessbench.v1.author import generate
from chessbench.v1.cli import main
from chessbench.v1.config import Settings
from chessbench.v1.datasets import Position, Suite
from chessbench.v1.policy import Policy
from chessbench.v1.study import Participant, Responses, analyse, prepare, calibrate


def sample():
    return Policy.model_validate({"format_version": 1, "name": "fixture", "rules": [{"id": "r", "name": "Move"}]})


def suite():
    return Suite(split="development", source_kind="synthetic", positions=[
        Position(id="one", source_game="game1"), Position(id="two", source_game="game2", moves=["e2e4"])])


def test_author_returns_typed_policy_and_resumes_without_another_request(tmp_path):
    calls = []
    def transport(request):
        calls.append(request)
        assert "tools" not in request
        return {"model": "resolved", "choices": [{"message": {"content": sample().model_dump_json()}}], "usage": {"total_tokens": 20}}
    cfg, out = Settings(), tmp_path / "author" / "session.json"
    result = generate("test/model", cfg, out, mode="single", transport=transport)
    assert result["status"] == "valid"
    assert result["attempts"][0]["usage"]["total_tokens"] == 20
    assert generate("test/model", cfg, out, mode="single", transport=transport) == result
    assert len(calls) == 1
    with pytest.raises(ValueError, match="mismatch"):
        generate("different/model", cfg, out, mode="single", transport=transport)


def test_invalid_submission_is_not_an_infrastructure_failure(tmp_path):
    result = generate("test/model", Settings(), tmp_path / "a" / "session.json",
                      mode="single",
                      transport=lambda _: {"choices": [{"message": {"content": '{"wrong": true}'}}]})
    assert result["status"] == "invalid_submission"
    assert result["constitution"] is None


def test_nontext_submission_is_invalid_and_can_be_repaired(tmp_path):
    calls = []
    def transport(request):
        calls.append(request)
        content = None if len(calls) == 1 else sample().model_dump_json()
        return {"choices": [{"message": {"content": content}}]}
    result = generate("test/model", Settings(), tmp_path / "a" / "session.json", mode="recursive", cycles=2, transport=transport)
    assert result["status"] == "valid"
    assert "validation_error" in result["attempts"][0]["feedback"]
    assert isinstance(calls[1]["messages"][-2]["content"], str)


def test_cannot_expose_test_suite_to_author(tmp_path):
    with pytest.raises(ValueError, match="public development"):
        generate("test/model", Settings(), tmp_path / "a" / "session.json", mode="development",
                 dev_suite=suite().model_copy(update={"split": "test"}), dev_labels={})


def test_participant_packets_keep_answers_private_and_reject_placeholder_data(tmp_path):
    participants = [Participant(id=f"p{i}", stratum="casual") for i in range(6)]
    prepare(sample(), suite(), participants, Settings(), tmp_path / "study")
    for p in participants:
        packet = tmp_path / "study" / "participants" / p.id
        assert (packet / "guide.md").exists()
        assert not (packet / "answer-key.json").exists()
    data = json.loads((tmp_path / "study" / "participants" / "p0" / "response-template.json").read_text())
    with pytest.raises(ValueError, match="placeholders"):
        analyse(tmp_path / "study", Responses.model_validate(data))


def test_synthetic_observations_cannot_establish_human_usability(tmp_path):
    participants = [Participant(id=f"p{i}", stratum="casual") for i in range(6)]
    manifest = prepare(sample(), suite(), participants, Settings(), tmp_path / "study")
    key = json.loads((tmp_path / "study" / "private" / "answer-key.json").read_text())
    data = {"study_fingerprint": manifest["fingerprint"], "observation_kind": "synthetic", "positions": [
        {"participant": p.id, "position": pos, "seconds": 10.0, "move": row["permitted_moves"][0], "rule": row["rule"]}
        for p in participants for pos, row in key.items()]}
    report = analyse(tmp_path / "study", Responses.model_validate(data))
    assert report["usability_status"] == "not_measured"
    assert report["positions"]["constitution"]["missing_positions"] == 0
    assert report["positions"]["constitution"]["compliant_move"]["mean"] == 1
    with pytest.raises(ValueError, match="human"):
        calibrate(report)


def test_duplicate_observations_rejected(tmp_path):
    manifest = prepare(sample(), suite(), [Participant(id="p", stratum="casual")], Settings(), tmp_path / "s")
    row = {"participant": "p", "position": "one", "seconds": 1.0, "move": "a2a3"}
    response = Responses.model_validate({"study_fingerprint": manifest["fingerprint"], "observation_kind": "synthetic", "positions": [row, row]})
    with pytest.raises(ValueError, match="duplicate"):
        analyse(tmp_path / "s", response)


def test_cli_build_and_trace_do_not_invoke_a_builder(tmp_path):
    policy = tmp_path / "policy.json"
    policy.write_text(sample().model_dump_json())
    assert main(["build", str(policy), "--workspace", str(tmp_path / "build")]) == 0
    assert not (tmp_path / "build" / "bot.py").exists()
    assert main(["trace", str(policy), "--out", str(tmp_path / "trace.json")]) == 0
    assert json.loads((tmp_path / "trace.json").read_text())["move"] == "a2a3"
