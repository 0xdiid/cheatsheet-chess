"""Explicit budget tiers and frozen opponent settings for v1."""

from pathlib import Path
import tomllib
from typing import Literal

from pydantic import Field, model_validator

from .policy import Strict
from .runtime import DEFAULT_COSTS

DEFAULT_AUTHORING_MODE = "development"
DEFAULT_AUTHORING_CYCLES = 3
DEFAULT_MAX_TOKENS = 16384
DEFAULT_REASONING_EFFORT = "low"
DEFAULT_TRIALS = 1
PUBLICATION_TRIALS = 5


class AuthoringData(Strict):
    """Dataset locations kept out of the model-visible game settings."""

    dev_suite: str | None = None
    dev_labels: str | None = None
    test_suite: str | None = None
    test_labels: str | None = None


def load_authoring_data(path: Path | None = None) -> dict[str, Path | None]:
    path = path or Path("chessbench.toml")
    data = tomllib.loads(path.read_text()).get("authoring", {}) if path.exists() else {}
    locations = AuthoringData.model_validate(data)
    return {key: (path.parent / value).resolve() if value else None
            for key, value in locations.model_dump().items()}


class Opponent(Strict):
    name: str
    kind: Literal["random", "taker", "greedy", "shallow", "stockfish", "uci"]
    nominal_elo: float = 800.0
    engine: str = "stockfish"
    command: list[str] = Field(default_factory=list)
    options: dict = Field(default_factory=dict)
    model_files: list[str] = Field(default_factory=list)
    depth: int = Field(default=8, ge=1, le=40)
    uci_elo: int | None = None
    nodes: int | None = Field(default=None, ge=1)


class Settings(Strict):
    tier: str = "guide1000-work1500"
    word_budget: int = Field(default=1000, ge=1, le=10000)
    effort_budget: int = Field(default=1500, ge=1, le=100000)
    game_effort_budget: int | None = Field(default=None, ge=1)
    max_memory: int = Field(default=256, ge=1, le=1024)
    move_timeout: float = Field(default=5.0, gt=0)
    games_per_opponent: int = Field(default=8, ge=2)
    max_plies: int = Field(default=400, ge=2, le=1024)
    seed: int = 0
    costs: dict[str, int] = Field(default_factory=lambda: dict(DEFAULT_COSTS))
    opponents: list[Opponent] = Field(default_factory=lambda: [
        Opponent(name="random", kind="random", nominal_elo=400.0),
        Opponent(name="taker", kind="taker", nominal_elo=600.0),
        Opponent(name="greedy", kind="greedy", nominal_elo=800.0),
        Opponent(name="shallow", kind="shallow", nominal_elo=1050.0),
        Opponent(name="sf-1320", kind="stockfish", nominal_elo=1320.0, uci_elo=1320),
    ], min_length=1)

    @model_validator(mode="after")
    def valid(self):
        if self.games_per_opponent % 2:
            raise ValueError("games_per_opponent must be even for paired colors")
        if len({o.name for o in self.opponents}) != len(self.opponents):
            raise ValueError("opponent names must be unique")
        if set(self.costs) != set(DEFAULT_COSTS) or any(type(v) is not int or v <= 0 for v in self.costs.values()):
            raise ValueError("every primitive cost must be a positive integer")
        return self


def load_settings(path: Path | None = None, **overrides):
    path = path or Path("chessbench.toml")
    data = tomllib.loads(path.read_text()).get("v1", {}) if path.exists() else {}
    merged = {**data, **{k: v for k, v in overrides.items() if v is not None}}
    if overrides.get("effort_budget") is not None:
        merged["tier"] = f"guide{merged.get('word_budget', 1000)}-work{overrides['effort_budget']}"
    return Settings.model_validate(merged)
