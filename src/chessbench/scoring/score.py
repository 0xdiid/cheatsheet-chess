"""Composite chessbench result: implied rating + quality score.

Quality score starts at 100 and takes deductions:
  - random fallbacks, weighted by why the ruleset failed:
      no_rule  (rules simply didn't cover the position)  weight 40
      illegal  (a rule produced an illegal move)          weight 60
      timeout  (bot exceeded the move budget)             weight 80
      error    (bot crashed)                              weight 80
    Each weight is multiplied by that fallback's share of all bot moves, so a
    bot playing 100% no-rule random moves scores 100 - 40 = 60 before other
    deductions, and a fully-covering ruleset takes none.
  - ignored rules: 20 * (ignored / (implemented + ignored)) from the build report.
  - a flat 50 if no constitution could be parsed at all (the bot is pure random).
"""

from __future__ import annotations

import math

from ..schema import BuildReport, Constitution, EvalReport, FallbackCounts, GameRecord
from .elo import performance_rating
from .referee import aggregate_fallbacks

FALLBACK_WEIGHTS = {"no_rule": 40.0, "illegal": 60.0, "timeout": 80.0, "error": 80.0}
IGNORED_RULE_WEIGHT = 20.0
NO_CONSTITUTION_PENALTY = 50.0

# Composite score: separates "smart" from "merely comprehensive".
#   skill      = max(0, rating - BASELINE_ELO), the premium over an empty
#                constitution (the random-mover anchor)
#   efficiency = skill per 100 words of constitution text
#   composite  = skill * (quality/100) / log2(2 + words/100)
# The log divisor grows slowly: a 1000-word constitution needs about 2.3x the
# skill of a 100-word one to reach the same composite, so padding a constitution
# with marginal rules costs more composite than it earns.
BASELINE_ELO = 400.0

# The headline. One number, and everything else in this file is a component of
# it or a guard on it.
#
#   aptitude = the share of the gap between guessing and perfect play that the
#              rules actually close, measured as agreement with the engine over
#              a stratified suite, under the effort budget. A constitution too
#              expensive for a person forfeits its moves, those forfeits score
#              as misses, and its aptitude collapses to zero on its own -- so
#              the human budget needs no term of its own here.
#
#   the divisor charges for length, unchanged from the older composite: a
#   1000-word constitution must close about 2.3x the gap of a 100-word one to
#   tie. Brevity is half the thing being measured, so it belongs in the score
#   rather than beside it.


def chessbench_score(accuracy: float, words: int, baseline_accuracy: float) -> float:
    """The single benchmark score: brevity-charged aptitude above guessing."""
    headroom = 1.0 - baseline_accuracy
    if headroom <= 0:
        return 0.0
    aptitude = max(0.0, min(1.0, (accuracy - baseline_accuracy) / headroom))
    if words <= 0:
        return 0.0
    return round(100.0 * aptitude / math.log2(2.0 + words / 100.0), 1)


def compile_report(
    games: list[GameRecord],
    build_report: BuildReport | None,
    constitution_parsed: bool = True,
    constitution: Constitution | None = None,
    rules_dropped_over_budget: int = 0,
    definitions_dropped_over_budget: int = 0,
) -> EvalReport:
    bot_moves, fallbacks = aggregate_fallbacks(games)
    rating, note = performance_rating([(g.opponent_elo, g.result) for g in games if g.result is not None])
    truncated = sum(g.result is None for g in games)
    if truncated:
        note = "; ".join(filter(None, [note, f"{truncated} unfinished games excluded; rating conditional on completion"]))

    components: dict[str, float] = {}
    for reason, weight in FALLBACK_WEIGHTS.items():
        count = getattr(fallbacks, reason)
        rate = (count / bot_moves) if bot_moves else 0.0
        components[f"fallback_{reason}"] = round(weight * rate, 2)

    if build_report is not None:
        implemented = len(build_report.implemented)
        ignored = len(build_report.ignored)
        frac = ignored / (implemented + ignored) if (implemented + ignored) else 0.0
        components["ignored_rules"] = round(IGNORED_RULE_WEIGHT * frac, 2)
    else:
        components["ignored_rules"] = 0.0

    components["no_constitution"] = 0.0 if constitution_parsed else NO_CONSTITUTION_PENALTY

    quality = max(0.0, round(100.0 - sum(components.values()), 2))

    length = constitution.length_metrics() if constitution is not None else None
    skill = max(0.0, rating - BASELINE_ELO)
    if length is not None and length.words > 0:
        efficiency = skill / (length.words / 100.0)
        composite = skill * (quality / 100.0) / math.log2(2.0 + length.words / 100.0)
    else:
        efficiency = 0.0
        composite = 0.0

    return EvalReport(
        games=games,
        bot_moves=bot_moves,
        fallbacks=fallbacks,
        rating=round(rating, 1),
        rating_note=note,
        quality_score=quality,
        score_components=components,
        length=length,
        efficiency=round(efficiency, 1),
        composite_score=round(composite, 1),
        rules_dropped_over_budget=rules_dropped_over_budget,
        definitions_dropped_over_budget=definitions_dropped_over_budget,
    )
