"""Implied-rating math: maximum-likelihood performance rating.

Given game results against opponents of known (nominal) rating, find the rating
r maximizing the likelihood under the standard Elo logistic model
E = 1 / (1 + 10^((opp - r)/400)). Draws count 0.5.

Opponent anchors below stockfish's floor (random ≈ 400, greedy ≈ 800) are
nominal: chessbench ratings are internally consistent, not FIDE ratings.
"""

from __future__ import annotations

MARGIN = 800.0  # clamp: a perfect/zero score can't push rating beyond anchors ± MARGIN


def expected_score(rating: float, opponent: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((opponent - rating) / 400.0))


def performance_rating(results: list[tuple[float, float]]) -> tuple[float, str]:
    """results: [(opponent_elo, score)] with score in {0, 0.5, 1}.

    Returns (rating, note). note flags clamped (all-win/all-loss) estimates.
    """
    if not results:
        return 0.0, "no games"
    opponents = [o for o, _ in results]
    lo, hi = min(opponents) - MARGIN, max(opponents) + MARGIN
    total = sum(s for _, s in results)

    if total == 0:
        return lo, f"lost every game; rating clamped to floor ({lo:.0f})"
    if total == len(results):
        return hi, f"won every game; rating clamped to ceiling ({hi:.0f})"

    # d(loglik)/dr ∝ sum(score - expected), strictly decreasing in r → bisect.
    def gradient(r: float) -> float:
        return sum(s - expected_score(r, o) for o, s in results)

    for _ in range(200):
        mid = (lo + hi) / 2.0
        if gradient(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0, ""
