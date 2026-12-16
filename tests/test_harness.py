"""Recursive-tools harness tests using a fake agent command (no network)."""

import json
from pathlib import Path

from chessbench.config import Config
from chessbench.harness.runner import run_session

# Fake opencode: argv = workdir, log_path, fail_cycle, prompt. Counts cycles in
# the workspace (proving it persists), logs what it saw, and writes a versioned
# constitution.json (or garbage on the failing cycle).
FAKE_AGENT = """\
import json, os, sys

workdir, log_path, fail_cycle, prompt = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
counter = os.path.join(workdir, "count.txt")
n = (int(open(counter).read()) if os.path.exists(counter) else 0) + 1
open(counter, "w").write(str(n))

cpath = os.path.join(workdir, "constitution.json")
with open(log_path, "a") as f:
    f.write(json.dumps({
        "cycle": n,
        "prompt_head": prompt[:200],
        "had_constitution": os.path.exists(cpath),
        "path_head": os.environ.get("PATH", "").split(os.pathsep)[0],
    }) + "\\n")

if n == fail_cycle:
    open(cpath, "w").write("not json")
else:
    json.dump({
        "name": f"v{n}",
        "definitions": [],
        "rules": [{"statement": f"Always play the first legal pawn move (cycle {n})."}],
    }, open(cpath, "w"))
"""


def _cfg(tmp_path: Path, fail_cycle: int = 0) -> tuple[Config, Path]:
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT)
    log = tmp_path / "log.jsonl"
    cfg = Config(harness_tools_command=[
        "python3", str(script), "{dir}", str(log), str(fail_cycle), "{prompt}",
    ])
    return cfg, log


def _read_log(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_recursive_tools_persists_workspace_and_refines(tmp_path):
    cfg, log = _cfg(tmp_path)
    session = run_session("recursive-tools", cfg, model="test/model", cycles=3)

    assert session.mode == "recursive-tools"
    assert session.cycles == 3
    assert session.parse_error is None
    # count.txt survived across cycles, so the workspace persisted
    assert session.constitution is not None
    assert session.constitution.name == "v3"

    entries = _read_log(log)
    assert [e["cycle"] for e in entries] == [1, 2, 3]
    # cycle 1 gets the initial tools prompt, later cycles the refinement prompt
    assert "refinement" not in entries[0]["prompt_head"]
    assert "refinement cycle 2 of 3" in entries[1]["prompt_head"]
    assert "refinement cycle 3 of 3" in entries[2]["prompt_head"]
    # the previous constitution is materialized before each refinement cycle
    assert not entries[0]["had_constitution"]
    assert entries[1]["had_constitution"]
    # the stockfish shim leads the PATH
    assert all(e["path_head"].endswith(".shims") for e in entries)


def test_recursive_tools_keeps_last_good_constitution(tmp_path):
    cfg, log = _cfg(tmp_path, fail_cycle=2)
    session = run_session("recursive-tools", cfg, model="test/model", cycles=2)

    assert session.constitution is not None
    assert session.constitution.name == "v1"
    assert "cycle 2" in session.parse_error
