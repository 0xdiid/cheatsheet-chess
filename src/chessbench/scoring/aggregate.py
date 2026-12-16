"""Average several trials of the same benchmark configuration.

A single run mixes model skill with run-to-run noise: the tested LLM samples a
different constitution every time, the builder agent compiles it differently,
and the ladder games themselves are stochastic. Repeating the whole pass N
times and reporting mean +/- stdev is what makes two models comparable.
"""

from __future__ import annotations

import statistics
from collections import Counter

from ..schema import AggregateReport, EvalReport, Stat


def stat(values: list[float]) -> Stat:
    if not values:
        return Stat()
    return Stat(
        mean=round(statistics.fmean(values), 2),
        stdev=round(statistics.stdev(values), 2) if len(values) > 1 else 0.0,
        min=min(values),
        max=max(values),
        n=len(values),
        values=values,
    )


def _fallback_rate(report: EvalReport) -> float:
    return round(report.fallbacks.total() / report.bot_moves, 3) if report.bot_moves else 0.0


def _note_summary(reports: list[EvalReport]) -> str:
    """Rating notes (floor/ceiling clamps) with how many trials hit each."""
    counts = Counter(r.rating_note for r in reports if r.rating_note)
    if not counts:
        return ""
    return "; ".join(f"{n}/{len(reports)} trials: {note}" for note, n in counts.most_common())


def aggregate_reports(
    reports: list[EvalReport],
    *,
    requested_trials: int | None = None,
    trial_dirs: list[str] | None = None,
    seeds: list[int] | None = None,
    errors: list[str] | None = None,
) -> AggregateReport:
    errors = list(errors or [])
    lengths = [r.length for r in reports if r.length is not None]
    return AggregateReport(
        trials=len(reports),
        requested_trials=requested_trials if requested_trials is not None else len(reports),
        failed_trials=len(errors),
        trial_dirs=list(trial_dirs or []),
        seeds=list(seeds or []),
        errors=errors,
        score=stat([r.score for r in reports if r.score is not None]),
        rating=stat([r.rating for r in reports]),
        rating_note=_note_summary(reports),
        quality_score=stat([r.quality_score for r in reports]),
        efficiency=stat([r.efficiency for r in reports]),
        composite_score=stat([r.composite_score for r in reports]),
        words=stat([float(m.words) for m in lengths]),
        rules_total=stat([float(m.rules_total) for m in lengths]),
        definitions=stat([float(m.definitions) for m in lengths]),
        fallback_rate=stat([_fallback_rate(r) for r in reports]),
    )
