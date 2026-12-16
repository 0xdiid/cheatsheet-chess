"""Persistent scores-by-model tracking.

Every scored run appends one entry to a leaderboard JSON file (default
runs/leaderboard.json). `chessbench leaderboard` renders it as a table.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from .config import Config
from .schema import AggregateReport, EvalReport


class LeaderboardEntry(BaseModel):
    timestamp: str
    model: str
    mode: str
    cycles: int = 1
    seed: int = 0
    builder_model: str = ""
    workdir: str = ""
    trials: int = 1  # trials averaged into this row
    # The headline. Everything below it is a component or a guard.
    score: float = 0.0
    rating: float = 0.0
    rating_note: str = ""
    quality_score: float = 0.0
    efficiency: float = 0.0
    composite_score: float = 0.0
    words: Optional[int] = None
    rules_total: Optional[int] = None
    definitions: Optional[int] = None
    fallback_rate: float = 0.0
    # Probe verdict, when the run was probed. Overall accuracy is the number
    # that holds still: it reproduces to within 2 points on a held-out split,
    # while per-class accuracy at 50 positions swings by up to 20. The weak
    # class is recorded but stays out of the table, because at this sample size
    # it is a direction to look, not a verdict to publish.
    probe_worst_class: Optional[str] = None
    probe_worst_accuracy: Optional[float] = None
    probe_worst_acpl: Optional[float] = None
    probe_mean_acpl: Optional[float] = None
    probe_accuracy: Optional[float] = None
    # spread across trials (0.0 for a single trial)
    rating_stdev: float = 0.0
    quality_stdev: float = 0.0
    efficiency_stdev: float = 0.0
    composite_stdev: float = 0.0
    error: Optional[str] = None


def entry_from_aggregate(
    aggregate: AggregateReport,
    *,
    model: str,
    mode: str,
    cycles: int,
    seed: int,
    cfg: Config,
    workdir: Path,
) -> LeaderboardEntry:
    """One row holding the mean of a repeated run, with its spread."""
    def maybe_int(stat) -> Optional[int]:
        return round(stat.mean) if stat.n else None

    return LeaderboardEntry(
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        model=model,
        mode=mode,
        cycles=cycles,
        seed=seed,
        builder_model=cfg.builder_model,
        workdir=str(workdir),
        trials=aggregate.trials,
        score=round(aggregate.score.mean, 1) if aggregate.score.n else 0.0,
        rating=round(aggregate.rating.mean, 1),
        rating_note=aggregate.rating_note,
        quality_score=round(aggregate.quality_score.mean, 2),
        efficiency=round(aggregate.efficiency.mean, 1),
        composite_score=round(aggregate.composite_score.mean, 1),
        words=maybe_int(aggregate.words),
        rules_total=maybe_int(aggregate.rules_total),
        definitions=maybe_int(aggregate.definitions),
        fallback_rate=round(aggregate.fallback_rate.mean, 3),
        rating_stdev=aggregate.rating.stdev,
        quality_stdev=aggregate.quality_score.stdev,
        efficiency_stdev=aggregate.efficiency.stdev,
        composite_stdev=aggregate.composite_score.stdev,
    )


def error_entry(model: str, mode: str, cycles: int, seed: int, cfg: Config, error: str) -> LeaderboardEntry:
    return LeaderboardEntry(
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        model=model, mode=mode, cycles=cycles, seed=seed,
        builder_model=cfg.builder_model, error=error[:500],
    )


def load_entries(path: Path) -> list[LeaderboardEntry]:
    if not path.exists():
        return []
    return [LeaderboardEntry.model_validate(e) for e in json.loads(path.read_text())]


def append_entry(path: Path, entry: LeaderboardEntry) -> None:
    entries = load_entries(path)
    entries.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([e.model_dump() for e in entries], indent=2))


SORT_KEYS = ("score", "composite_score", "rating", "efficiency", "quality_score",
             "probe_accuracy", "probe_worst_accuracy",
             "probe_worst_acpl", "probe_mean_acpl")

# Lower is better for these, so the table sorts them the other way.
ASCENDING = {"probe_worst_acpl", "probe_mean_acpl"}


def attach_probe(entry: "LeaderboardEntry", probe_report: dict) -> "LeaderboardEntry":
    """Fold a probe_report.json into a leaderboard row."""
    entry.probe_worst_class = probe_report.get("worst_class") or None
    entry.probe_worst_accuracy = _round(probe_report.get("worst_accuracy"), 3)
    entry.probe_worst_acpl = _round(probe_report.get("worst_loss"), 0)
    entry.probe_mean_acpl = _round(probe_report.get("mean_loss"), 0)
    entry.probe_accuracy = _round(probe_report.get("accuracy"), 3)
    return entry


def _round(value, digits):
    return None if value is None else round(float(value), digits)


def render_table(entries: list[LeaderboardEntry], sort_key: str = "score") -> str:
    if not entries:
        return "leaderboard is empty"
    scored = [e for e in entries if e.error is None]
    failed = [e for e in entries if e.error is not None]
    # An entirely unprobed leaderboard has no scores to sort by; fall back to
    # the older composite rather than rendering an arbitrary order.
    if sort_key == "score" and not any(e.score for e in scored):
        sort_key = "composite_score"
    ascending = sort_key in ASCENDING
    missing = float("inf") if ascending else float("-inf")

    def key(entry):
        value = getattr(entry, sort_key)
        return missing if value is None else value

    scored.sort(key=key, reverse=not ascending)
    probed = [e for e in scored if e.probe_worst_acpl is not None]

    show_probe = bool(probed)
    header = (
        f"{'model':<34} {'mode':<9} {'n':>3} {'SCORE':>6} {'rating':>7} {'quality':>7} "
        f"{'words':>6} {'rules':>5} {'fb%':>5}"
        + (f"  {'found':>6}" if show_probe else "")
        + "  date"
    )
    lines = [header, "-" * len(header)]
    for e in scored:
        lines.append(
            f"{e.model:<34} {e.mode:<9} {e.trials:>3} {e.score:>6.1f} {e.rating:>7.0f} "
            f"{e.quality_score:>7.1f} "
            f"{e.words if e.words is not None else '-':>6} "
            f"{e.rules_total if e.rules_total is not None else '-':>5} "
            f"{e.fallback_rate * 100:>4.0f}%"
            + (f"  {('-' if e.probe_accuracy is None else f'{e.probe_accuracy * 100:.0f}%'):>6}"
               if show_probe else "")
            + f"  {e.timestamp[:10]}"
        )
    for e in failed:
        lines.append(f"{e.model:<34} {e.mode:<9} FAILED: {e.error}  {e.timestamp[:10]}")
    return "\n".join(lines)
