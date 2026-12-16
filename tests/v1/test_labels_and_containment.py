import json
from pathlib import Path

import chess
import chess.engine
import pytest

from chessbench.sandbox import legacy_container_command
from chessbench.v1.datasets import Position, Suite
from chessbench.v1.labels import label_suite, validate_labels
from chessbench.v1.records import read_sealed, seal, write_json


def test_root_labels_preserve_large_cp_values_and_cache_identity(tmp_path, monkeypatch):
    calls = []
    class Engine:
        id = {"name": "test-engine"}
        options = {"UCI_ShowWDL": True, "Clear Hash": None}
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def configure(self, options): pass
        def analyse(self, board, limit, *, multipv, game):
            calls.append((board.fen(), limit.nodes, multipv))
            moves = sorted(board.legal_moves, key=lambda m: m.uci())
            return [{"pv": [move], "score": chess.engine.PovScore(chess.engine.Cp(2500 if i == 0 else 1200), board.turn)} for i, move in enumerate(moves)]
    binary = tmp_path / "engine"
    binary.write_text("binary version one")
    binary.chmod(0o755)
    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", lambda _: Engine())
    suite = Suite(split="development", source_kind="synthetic", positions=[Position(id="p", source_game="g")])
    path = tmp_path / "labels.json"
    labels = label_suite(suite, str(binary), out=path)
    assert len(calls) == 2
    assert all(c[2] == 20 for c in calls)
    assert labels["positions"]["p"]["random_accuracy"] == .05
    assert labels["positions"]["p"]["moves"]["a2a4"]["raw_loss_cp"] == 1300
    assert labels["positions"]["p"]["moves"]["a2a4"]["cp"] == 1200
    assert label_suite(suite, str(binary), out=path) == labels
    assert len(calls) == 2
    binary.write_text("binary version two")
    with pytest.raises(ValueError, match="mismatch"):
        label_suite(suite, str(binary), out=path)
    labels["positions"]["p"]["moves"].pop("a2a4")
    with pytest.raises(ValueError, match="checksum"):
        validate_labels(suite, labels)


def test_legacy_container_is_pinned_restricted_and_has_no_secret_environment(tmp_path, monkeypatch):
    monkeypatch.setattr("chessbench.sandbox.shutil.which", lambda _: "/usr/bin/docker")
    command = legacy_container_command("sha256:" + "a" * 64, tmp_path, tmp_path, {
        "OPENROUTER_API_KEY": "must-not-appear", "CHESSBENCH_EFFORT_BUDGET": "300"})
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--user=65534:65534" in command
    assert "--cap-drop=ALL" in command
    assert "must-not-appear" not in " ".join(command)
    assert "CHESSBENCH_EFFORT_BUDGET=300" in command
    with pytest.raises(ValueError, match="immutable"):
        legacy_container_command("latest", tmp_path, tmp_path, {})


def test_artifact_integrity_is_checked_on_resume(tmp_path):
    path = tmp_path / "artifact.json"
    write_json(path, seal({"value": 1}))
    assert read_sealed(path)["value"] == 1
    data = json.loads(path.read_text())
    data["value"] = 2
    write_json(path, data)
    with pytest.raises(ValueError, match="checksum"):
        read_sealed(path)
