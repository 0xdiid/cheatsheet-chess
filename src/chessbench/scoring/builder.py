"""Builder: hand a constitution to our sandboxed coding agent and get back a bot.

The builder agent (opencode + openrouter by default) runs in an isolated
workspace containing only constitution.json and the compiler prompt. Nothing
from this phase is ever fed back to the LLM that authored the constitution.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import chess
from pydantic import ValidationError

from .. import prompts
from ..config import Config
from ..schema import BuildReport, Constitution
from .referee import BotProcess


class BuildError(RuntimeError):
    pass


def prepare_workspace(constitution: Constitution, workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "constitution.json").write_text(constitution.model_dump_json(indent=2))
    (workspace / "BUILDER_PROMPT.md").write_text(prompts.builder_prompt())


def run_builder_agent(workspace: Path, cfg: Config) -> str:
    prompt = (
        "Read BUILDER_PROMPT.md in the current directory and follow it exactly. "
        "It tells you to compile constitution.json into bot.py plus build_report.json."
    )
    cmd = [
        arg.replace("{model}", cfg.builder_model)
        .replace("{prompt}", prompt)
        .replace("{dir}", str(workspace.resolve()))
        for arg in cfg.builder_command
    ]
    # cwd alone is not enough: some agent CLIs trust the inherited $PWD
    env = dict(os.environ, PWD=str(workspace.resolve()))
    try:
        proc = subprocess.run(
            cmd, cwd=workspace, env=env, capture_output=True, text=True,
            timeout=cfg.builder_timeout,
        )
    except FileNotFoundError as e:
        raise BuildError(
            f"builder command not found: {cmd[0]!r}. Install opencode "
            "(https://opencode.ai) or set builder_command in chessbench.toml."
        ) from e
    except subprocess.TimeoutExpired as e:
        raise BuildError(f"builder agent timed out after {cfg.builder_timeout}s") from e
    (workspace / "builder_transcript.txt").write_text(
        proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else "")
    )
    if proc.returncode != 0:
        raise BuildError(
            f"builder agent exited {proc.returncode}\nstdout:\n{proc.stdout[-2000:]}"
            f"\nstderr:\n{proc.stderr[-2000:]}"
        )
    return proc.stdout


def smoke_test(workspace: Path, move_timeout: float) -> None:
    """The bot must respond to the starting position with a legal move or NONE."""
    if not (workspace / "bot.py").exists():
        raise BuildError("builder agent did not produce bot.py")
    with BotProcess(workspace, move_timeout=move_timeout) as bot:
        uci, reason = bot.choose(chess.STARTING_FEN)
        if reason in ("error", "timeout"):
            raise BuildError(f"bot smoke test failed on the starting position: {reason}")
        if uci is not None:
            try:
                legal = chess.Move.from_uci(uci) in chess.Board().legal_moves
            except ValueError:
                legal = False
            if not legal:
                raise BuildError(f"bot smoke test returned illegal move {uci!r}")


def load_build_report(workspace: Path) -> BuildReport | None:
    path = workspace / "build_report.json"
    if not path.exists():
        return None
    try:
        return BuildReport.model_validate(json.loads(path.read_text()))
    except (json.JSONDecodeError, ValidationError):
        return None


def build_bot(constitution: Constitution, workspace: Path, cfg: Config) -> BuildReport | None:
    """Full build: prepare workspace, run agent, smoke-test. Returns the build report."""
    prepare_workspace(constitution, workspace)
    run_builder_agent(workspace, cfg)
    smoke_test(workspace, cfg.move_timeout)
    return load_build_report(workspace)
