"""Harness: run a benchmark session against the LLM under test.

Modes:
  single         , one OpenRouter chat completion, no tools.
  tools          , one opencode session in a scratch workspace (shell/file tools).
  recursive      , N chat-completion cycles; each cycle refines the previous
                    constitution. The model sees static self-info (length
                    metrics, jargon lint) but never evaluation feedback.
  recursive-tools, N opencode sessions in one persistent workspace; each cycle
                    refines constitution.json, and the model can script its own
                    checks (python-chess venv provided, Stockfish blocked).
                    Same sandbox rule: never evaluation feedback.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from pydantic import ValidationError

from .. import prompts
from ..config import Config
from ..jsonutil import JsonExtractError, extract_json
from ..schema import Constitution, SessionResult
from ..validation import lint


class HarnessError(RuntimeError):
    pass


def _chat(cfg: Config, model: str, prompt: str) -> str:
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise HarnessError("OPENROUTER_API_KEY is not set")
    resp = httpx.post(
        f"{cfg.openrouter_base}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=600.0,
    )
    resp.raise_for_status()
    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as e:
        raise HarnessError(f"unexpected OpenRouter response: {data}") from e


def _parse_constitution(raw: str) -> Constitution:
    return Constitution.model_validate(extract_json(raw))


def _run_single(cfg: Config, model: str) -> tuple[Constitution | None, str, str | None]:
    raw = _chat(cfg, model, prompts.bench_prompt("single", cfg))
    try:
        return _parse_constitution(raw), raw, None
    except (JsonExtractError, ValidationError) as e:
        return None, raw, str(e)


MAX_LINT_LINES = 15


def _self_report(constitution: Constitution, cfg: Config) -> str:
    """Static facts about the previous constitution for the refinement prompt.

    Only what the pipeline can compute without playing a game: length metrics,
    the word budget, and the advisory jargon lint. Never evaluation feedback.
    """
    m = constitution.length_metrics()
    lines = [
        f"- {m.words} words ({m.definitions} definitions, {m.rules_top_level} "
        f"top-level rules, {m.rules_total} rule nodes)."
    ]
    if cfg.word_budget > 0:
        if m.words > cfg.word_budget:
            lines.append(
                f"- OVER the {cfg.word_budget}-word budget by {m.words - cfg.word_budget} "
                "words: repair the constitution before evaluation; nothing will be trimmed."
            )
        else:
            lines.append(f"- Within the {cfg.word_budget}-word budget "
                         f"({cfg.word_budget - m.words} words to spare).")
    warnings = lint(constitution)
    if warnings:
        lines.append(f"- Jargon lint, {len(warnings)} term(s) that look undefined "
                     "(each may get its rule discarded at build time):")
        for w in warnings[:MAX_LINT_LINES]:
            lines.append(f"  - {w.rule_path}: \"{w.term}\" in {w.statement!r}")
        if len(warnings) > MAX_LINT_LINES:
            lines.append(f"  - ... and {len(warnings) - MAX_LINT_LINES} more.")
    else:
        lines.append("- Jargon lint: no likely-undefined terms found.")
    return "\n".join(lines)


def _run_recursive(cfg: Config, model: str, cycles: int) -> tuple[Constitution | None, str, str | None]:
    constitution: Constitution | None = None
    raw = ""
    error: str | None = None
    for cycle in range(1, cycles + 1):
        if constitution is None:
            prompt = prompts.bench_prompt("single", cfg)
        else:
            prev = constitution.model_dump_json(indent=2)
            prompt = prompts.refine_prompt(prev, cycle, cycles, cfg, _self_report(constitution, cfg))
        raw = _chat(cfg, model, prompt)
        try:
            constitution = _parse_constitution(raw)
            error = None
        except (JsonExtractError, ValidationError) as e:
            # Keep the last good constitution; a failed refinement doesn't erase it.
            error = f"cycle {cycle}: {e}"
    return constitution, raw, error


def _tools_session(cfg: Config, model: str, prompt: str, workdir: str,
                   env: dict[str, str] | None = None) -> str:
    """One opencode session in workdir; returns the transcript."""
    # opencode namespaces openrouter models as openrouter/<model-id>
    agent_model = model if model.startswith("openrouter/") else f"openrouter/{model}"
    cmd = [
        arg.replace("{model}", agent_model)
        .replace("{prompt}", prompt)
        .replace("{dir}", workdir)
        for arg in cfg.harness_tools_command
    ]
    env = dict(os.environ if env is None else env, PWD=workdir)
    proc = subprocess.run(
        cmd, cwd=workdir, env=env, capture_output=True, text=True,
        timeout=cfg.harness_tools_timeout,
    )
    return proc.stdout + ("\n" + proc.stderr if proc.stderr else "")


def _read_workspace_constitution(workdir: Path, raw: str) -> tuple[Constitution | None, str | None]:
    """Parse constitution.json from the workspace, else scrape the transcript."""
    out_file = workdir / "constitution.json"
    try:
        if out_file.exists():
            obj = json.loads(out_file.read_text())
            return Constitution.model_validate(obj), None
        return _parse_constitution(raw), None
    except (JsonExtractError, ValidationError, json.JSONDecodeError) as e:
        return None, str(e)


def _run_tools(cfg: Config, model: str) -> tuple[Constitution | None, str, str | None]:
    """Run the tested model through opencode in a scratch workspace."""
    with tempfile.TemporaryDirectory(prefix="chessbench-session-") as workdir:
        raw = _tools_session(cfg, model, prompts.bench_prompt("tools", cfg), workdir)
        constitution, error = _read_workspace_constitution(Path(workdir), raw)
        return constitution, raw, error


def _prepare_hybrid_workspace(workdir: Path) -> str:
    """Set up the persistent recursive-tools workspace.

    Shims Stockfish off the PATH (the model must not rebuild the evaluation
    ladder locally) and best-effort provisions a venv that can import
    python-chess for the model's own scripted checks. Returns the workspace
    note injected into every cycle's prompt.
    """
    shims = workdir / ".shims"
    shims.mkdir(exist_ok=True)
    shim = shims / "stockfish"
    shim.write_text("#!/bin/sh\necho 'stockfish is not available in this sandbox' >&2\nexit 1\n")
    shim.chmod(0o755)

    venv_ok = False
    venv = workdir / ".venv"
    try:
        subprocess.run(
            [sys.executable, "-m", "venv", "--system-site-packages", str(venv)],
            check=True, capture_output=True, timeout=120,
        )
        subprocess.run(
            [str(venv / "bin" / "python"), "-c", "import chess"],
            check=True, capture_output=True, timeout=30,
        )
        venv_ok = True
    except (subprocess.SubprocessError, OSError):
        pass

    note = ("This workspace persists across every cycle of this session: notes, "
            "scratch scripts, and test files you leave here will still be present "
            "in later cycles. ")
    if venv_ok:
        note += ("`.venv/bin/python` can import the `chess` (python-chess) package "
                 "for prototyping. ")
    note += "The Stockfish binary is not available in this sandbox."
    return note


def _run_recursive_tools(cfg: Config, model: str, cycles: int) -> tuple[Constitution | None, str, str | None]:
    constitution: Constitution | None = None
    raw = ""
    error: str | None = None
    with tempfile.TemporaryDirectory(prefix="chessbench-session-") as tmp:
        workdir = Path(tmp)
        note = _prepare_hybrid_workspace(workdir)
        env = dict(os.environ)
        env["PATH"] = str(workdir / ".shims") + os.pathsep + env.get("PATH", "")
        for cycle in range(1, cycles + 1):
            if constitution is None:
                prompt = prompts.bench_prompt("tools", cfg, note=note)
            else:
                # Canonical previous version, even if it was scraped from a transcript.
                (workdir / "constitution.json").write_text(constitution.model_dump_json(indent=2))
                prompt = prompts.refine_tools_prompt(
                    cycle, cycles, cfg, _self_report(constitution, cfg), note=note,
                )
            raw = _tools_session(cfg, model, prompt, str(workdir), env=env)
            parsed, err = _read_workspace_constitution(workdir, raw)
            if parsed is not None:
                constitution, error = parsed, None
            else:
                # Keep the last good constitution; a failed refinement doesn't erase it.
                error = f"cycle {cycle}: {err}"
    return constitution, raw, error


def run_session(mode: str, cfg: Config, model: str | None = None, cycles: int | None = None) -> SessionResult:
    model = model or cfg.harness_model
    cycles = cycles or cfg.recursive_cycles
    if mode == "single":
        constitution, raw, error = _run_single(cfg, model)
        cycles = 1
    elif mode == "tools":
        constitution, raw, error = _run_tools(cfg, model)
        cycles = 1
    elif mode == "recursive":
        constitution, raw, error = _run_recursive(cfg, model, cycles)
    elif mode == "recursive-tools":
        constitution, raw, error = _run_recursive_tools(cfg, model, cycles)
    else:
        raise HarnessError(f"unknown mode: {mode!r} (expected single|tools|recursive|recursive-tools)")

    return SessionResult(
        mode=mode,
        model=model,
        cycles=cycles,
        constitution=constitution,
        parse_error=error,
        raw_output=None if constitution is not None else raw,
    )
