"""Configuration: defaults overridable via chessbench.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class OpponentCfg:
    name: str
    kind: str  # "random" | "taker" | "greedy" | "shallow" | "stockfish"
    elo: float  # nominal chessbench-Elo anchor used for rating math
    uci_elo: Optional[int] = None  # stockfish UCI_Elo (min 1320)
    skill_level: Optional[int] = None  # stockfish Skill Level 0-20 (alternative)
    # Stockfish search limit. Depth is deterministic and so keeps runs
    # reproducible from a seed; movetime is a fallback for anyone who wants
    # wall-clock behaviour and accepts the run-to-run drift that brings.
    depth: Optional[int] = 8
    movetime: Optional[float] = None  # seconds per move, used only when depth is None


DEFAULT_OPPONENTS = [
    OpponentCfg(name="random", kind="random", elo=400),
    OpponentCfg(name="taker", kind="taker", elo=600),
    OpponentCfg(name="greedy", kind="greedy", elo=800),
    OpponentCfg(name="shallow", kind="shallow", elo=1050),
    OpponentCfg(name="sf-1320", kind="stockfish", elo=1320, uci_elo=1320),
    OpponentCfg(name="sf-1600", kind="stockfish", elo=1600, uci_elo=1600),
    OpponentCfg(name="sf-1900", kind="stockfish", elo=1900, uci_elo=1900),
]


@dataclass
class Config:
    # referee
    stockfish_path: str = "stockfish"
    games_per_opponent: int = 4
    max_plies: int = 200
    move_timeout: float = 5.0
    # cap every bot at this many visited positions per move (0/None = uncapped);
    # holds search depth equal across constitutions instead of letting each one
    # pick its own budget
    eval_budget: Optional[int] = None
    # the human budget: steps of by-hand work a bot may spend per move, priced
    # by chessbench.scoring.effort (0/None = unmetered). This is the constraint
    # the benchmark is built around; every entry gets the same one.
    effort_budget: Optional[int] = None
    # The probe suite behind the headline score, and its label cache.
    probe_suite: str = "suite.json"
    probe_depth: int = 10
    probe_cache: str = ".chessbench_labels.json"
    opponents: list[OpponentCfg] = field(default_factory=lambda: list(DEFAULT_OPPONENTS))
    # scoring: constitutions over this many words are trimmed (trailing rules
    # first, then definitions) before the bot is built; 0 disables the cap
    word_budget: int = 1000
    # harness (the LLM under test)
    harness_model: str = "anthropic/claude-sonnet-4.5"
    recursive_cycles: int = 3
    openrouter_base: str = "https://openrouter.ai/api/v1"
    # tools-mode harness: agent command for the model under test ("{model}" and
    # "{prompt}" placeholders substituted; runs in a scratch workspace)
    harness_tools_command: list[str] = field(
        default_factory=lambda: ["opencode", "run", "--model", "{model}", "--dir", "{dir}", "{prompt}"]
    )
    harness_tools_timeout: float = 1800.0
    # builder (our sandboxed compiling agent; command runs in the bot workspace,
    # "{model}" and "{prompt}" placeholders are substituted)
    builder_model: str = "openrouter/anthropic/claude-sonnet-4.5"
    builder_command: list[str] = field(
        default_factory=lambda: ["opencode", "run", "--model", "{model}", "--dir", "{dir}", "{prompt}"]
    )
    builder_timeout: float = 1800.0


def load_config(path: Optional[Path] = None) -> Config:
    """Load chessbench.toml (explicit path, else ./chessbench.toml), else defaults."""
    cfg = Config()
    if path is None:
        candidate = Path("chessbench.toml")
        path = candidate if candidate.exists() else None
    if path is None:
        return cfg
    data = tomllib.loads(Path(path).read_text())
    for key in (
        "stockfish_path", "games_per_opponent", "max_plies", "move_timeout", "word_budget",
        "eval_budget", "effort_budget",
        "probe_suite", "probe_depth", "probe_cache",
        "harness_model", "recursive_cycles", "openrouter_base",
        "harness_tools_command", "harness_tools_timeout",
        "builder_model", "builder_command", "builder_timeout",
    ):
        if key in data:
            setattr(cfg, key, data[key])
    if "opponents" in data:
        cfg.opponents = [OpponentCfg(**o) for o in data["opponents"]]
    return cfg
