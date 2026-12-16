"""Pydantic models for constitutions, sessions, and reports."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term: str = Field(min_length=1)
    definition: str = Field(min_length=1)


class Rule(BaseModel):
    """A rule: a conditional statement, optionally qualified by nested conditions.

    `conditions` are themselves Rule objects whose statements qualify the parent
    (e.g. parent "Play the Scotch Gambit", condition "unless facing the Sicilian").
    """

    model_config = ConfigDict(extra="forbid")

    statement: str = Field(min_length=1)
    conditions: list["Rule"] = Field(default_factory=list)

    def rule_count(self) -> int:
        return 1 + sum(c.rule_count() for c in self.conditions)


class Constitution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    definitions: list[Definition] = Field(default_factory=list)
    rules: list[Rule] = Field(min_length=1)

    def top_level_rule_count(self) -> int:
        return len(self.rules)

    def total_rule_count(self) -> int:
        return sum(r.rule_count() for r in self.rules)

    def terms(self) -> set[str]:
        return {d.term.strip().lower() for d in self.definitions}

    def apply_word_budget(self, budget: int) -> tuple["Constitution", int, int]:
        """Reject oversized submissions; never silently alter their semantics.

        The tuple return preserves the legacy caller contract.
        """
        if budget <= 0 or self.length_metrics().words <= budget:
            return self, 0, 0
        raise ValueError(f"constitution has {self.length_metrics().words} words, exceeding {budget}; repair before evaluation")

    def length_metrics(self) -> "LengthMetrics":
        texts: list[str] = []
        for d in self.definitions:
            texts.append(d.term)
            texts.append(d.definition)

        def collect(rules: list[Rule]) -> None:
            for r in rules:
                texts.append(r.statement)
                collect(r.conditions)

        collect(self.rules)
        joined = " ".join(texts)
        total = self.total_rule_count()
        return LengthMetrics(
            definitions=len(self.definitions),
            rules_top_level=len(self.rules),
            rules_total=total,
            conditions=total - len(self.rules),
            words=len(joined.split()),
            chars=sum(len(t) for t in texts),
        )


class LengthMetrics(BaseModel):
    definitions: int
    rules_top_level: int
    rules_total: int  # every rule node, nested condition clauses included
    conditions: int
    words: int
    chars: int


class SessionResult(BaseModel):
    """Output of one benchmark session: what the tested LLM produced."""

    benchmark: str = "chessbench"
    version: str = "0.1.0"
    mode: str  # "single" | "tools" | "recursive" | "recursive-tools"
    model: str
    cycles: int = 1
    constitution: Optional[Constitution] = None
    parse_error: Optional[str] = None
    raw_output: Optional[str] = None  # kept when parsing failed


class IgnoredRule(BaseModel):
    rule: str
    reason: str


class BuildReport(BaseModel):
    """Written by the builder agent alongside bot.py."""

    model_config = ConfigDict(extra="allow")

    implemented: list[str] = Field(default_factory=list)
    ignored: list[IgnoredRule] = Field(default_factory=list)
    notes: str = ""


class FallbackCounts(BaseModel):
    no_rule: int = 0  # bot said no rule applies
    illegal: int = 0  # bot returned an illegal/unparseable move
    error: int = 0  # bot crashed
    timeout: int = 0  # bot exceeded the per-move time budget

    def total(self) -> int:
        return self.no_rule + self.illegal + self.error + self.timeout


class GameRecord(BaseModel):
    opponent: str
    opponent_elo: float
    bot_color: str  # "white" | "black"
    result: Optional[float]  # None for unfinished games; never an invented draw
    termination: str
    plies: int
    bot_moves: int
    fallbacks: FallbackCounts
    moves_uci: list[str] = Field(default_factory=list)


class EvalReport(BaseModel):
    fingerprint: Optional[str] = None
    benchmark_version: str = "legacy-exploratory-fixed"
    games: list[GameRecord]
    bot_moves: int
    fallbacks: FallbackCounts
    rating: float
    rating_note: str = ""
    quality_score: float = 0.0
    score_components: dict[str, float] = Field(default_factory=dict)
    length: Optional[LengthMetrics] = None
    efficiency: float = 0.0  # rating premium above baseline per 100 words
    composite_score: float = 0.0
    # trimmed before build because the constitution exceeded the word budget
    # The headline benchmark score: brevity-charged aptitude above guessing.
    # None when the run was not probed, since the score is defined by the probe.
    score: Optional[float] = None
    probe: Optional[dict] = None
    eval_budget: Optional[int] = None  # positions/move cap, None = uncapped
    effort_budget: Optional[int] = None  # steps/move cap, None = unmetered
    effort: Optional[dict] = None  # meter reading: peak steps/move, breakdown
    rules_dropped_over_budget: int = 0
    definitions_dropped_over_budget: int = 0


class Stat(BaseModel):
    """Distribution of one metric across repeated trials."""

    mean: float = 0.0
    stdev: float = 0.0  # sample stdev; 0.0 for a single trial
    min: float = 0.0
    max: float = 0.0
    n: int = 0
    values: list[float] = Field(default_factory=list)


class AggregateReport(BaseModel):
    """Mean of several independent trials of the same benchmark configuration.

    One trial is a full generate/build/evaluate pass; repeating it is the only
    way to separate a model's real skill from run-to-run noise.
    """

    trials: int = 0  # trials that produced a report
    requested_trials: int = 0
    failed_trials: int = 0
    trial_dirs: list[str] = Field(default_factory=list)
    seeds: list[int] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    rating: Stat = Field(default_factory=Stat)
    rating_note: str = ""
    quality_score: Stat = Field(default_factory=Stat)
    efficiency: Stat = Field(default_factory=Stat)
    composite_score: Stat = Field(default_factory=Stat)
    score: Stat = Field(default_factory=Stat)
    words: Stat = Field(default_factory=Stat)
    rules_total: Stat = Field(default_factory=Stat)
    definitions: Stat = Field(default_factory=Stat)
    fallback_rate: Stat = Field(default_factory=Stat)
