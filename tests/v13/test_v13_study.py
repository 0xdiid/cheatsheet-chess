from collections import Counter
import json

import pytest

from chessbench.v13 import study
from chessbench.v13.baselines import baseline
from chessbench.v13.records import read_sealed


@pytest.fixture
def packet(tmp_path):
    result = study.prepare(baseline("reference"), tmp_path)
    assert result["participants"] == 18
    key = read_sealed(tmp_path / "private" / "answer-key.json")
    data = json.loads((tmp_path / "observations.template.json").read_text())
    return tmp_path, key, data


def save(path, data):
    out = path / "observations.json"
    out.write_text(json.dumps(data))
    return out


def test_assignment_balances_condition_and_block_order_and_hides_keys(packet):
    path, key, data = packet
    assert set(Counter((p["condition"], p["rotation"]) for p in key["roster"]).values()) == {2}
    for p in key["roster"]:
        assert len({t["fen"] for t in p["tasks"]}) == len(p["tasks"])
        participant = json.loads((path / "participants" / p["id"] / "packet.json").read_text())
        assert "acceptable" not in json.dumps(participant)
        assert "decision" not in json.dumps(participant)
    result = study.analyse(path, save(path, data))
    assert result["human_validation"] == "not_measured"
    assert result["coverage"]["observed_responses"] == 0
    assert result["human_game_benefit"] is None


def observation(key):
    p = key["roster"][0]
    t = p["tasks"][0]
    answer = key["keys"][f"{p['id']}:{t['phase']}:{t['id']}"]
    return {"participant": p["id"], "phase": t["phase"], "task": t["id"], "move": answer["acceptable"][0],
            "seconds": 30, "lookups": 1, "errors": 0, "abandoned": False, "rule": None, "explanation": "Observed idea"}


def test_synthetic_data_never_establishes_human_validation(packet):
    path, key, data = packet
    data.update(kind="synthetic", responses=[observation(key)])
    result = study.analyse(path, save(path, data))
    assert result["human_validation"] == "not_measured"
    assert result["coverage"]["observed_responses"] == 1
    assert result["coverage"]["expected_responses"] > 1


def test_human_pilot_requires_provenance_and_keeps_missingness_visible(packet):
    path, key, data = packet
    data.update(kind="human", responses=[observation(key)])
    data["participants"] = [data["participants"][0]]
    with pytest.raises(ValueError, match="consent"):
        study.analyse(path, save(path, data))
    data["participants"][0].update(consented=True, chess_background="Knows legal chess, plays monthly", training_minutes=45,
        sessions={"first_use": "2026-09-10T10:00:00-06:00", "practiced": "2026-09-10T11:15:00-06:00", "retention": "2026-09-11T11:15:00-06:00"})
    result = study.analyse(path, save(path, data))
    assert result["human_validation"] == "observed_pilot"
    assert result["coverage"]["observed_participants"] == 1
    assert len(result["deviations"]) == 2
    assert result["human_game_benefit"] is None


def test_duplicate_and_misassigned_observations_rejected_but_human_illegal_moves_recorded(packet):
    path, key, data = packet
    row = observation(key)
    data.update(kind="synthetic", responses=[row, row])
    with pytest.raises(ValueError, match="duplicate"):
        study.analyse(path, save(path, data))
    data["responses"] = [{**row, "phase": "other"}]
    with pytest.raises(ValueError, match="misassigned"):
        study.analyse(path, save(path, data))
    data["responses"] = [{**row, "move": "a1a8"}]
    result = study.analyse(path, save(path, data))
    condition = key["roster"][0]["condition"]
    assert result["estimates"][f"{condition}:{row['phase']}"]["legal"]["mean"] == 0


def test_study_identity_and_time_values_are_validated(packet):
    path, key, data = packet
    data["study_fingerprint"] = "wrong"
    with pytest.raises(ValueError, match="different study"):
        study.analyse(path, save(path, data))
    data["study_fingerprint"] = key["fingerprint"]
    data.update(kind="synthetic", responses=[{**observation(key), "seconds": -1}])
    with pytest.raises(ValueError, match="nonnegative"):
        study.analyse(path, save(path, data))
