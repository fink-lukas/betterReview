"""Win-probability, move accuracy, volatility-weighted aggregation, and ACPL math."""

from __future__ import annotations

import math

WIN_PCT_SLOPE = -0.00368208
MATE_PROXY_CP = 1000.0
MAX_CP_LOSS = 500.0


def score_to_win_pct(eval_cp: int | None, mate_in: int | None) -> float:
    """Convert White-POV score to White win probability in [0.0, 100.0]."""
    if mate_in is not None:
        if mate_in > 0:
            return 100.0
        if mate_in < 0:
            return 0.0
        if eval_cp is not None and eval_cp > 0:
            return 100.0
        if eval_cp is not None and eval_cp < 0:
            return 0.0
        return 50.0
    if eval_cp is None:
        return 50.0
    clamped = max(-10000, min(10000, int(eval_cp)))
    return 50.0 + 50.0 * (2.0 / (1.0 + math.exp(WIN_PCT_SLOPE * clamped)) - 1.0)


def mover_win_pct(white_win_pct: float, side: str) -> float:
    """Return win percentage from the moving side's perspective."""
    return white_win_pct if side == "white" else 100.0 - white_win_pct


def move_accuracy(win_before: float, win_after: float) -> float:
    """Lichess-style exponential accuracy mapping from win% drop."""
    win_drop = max(0.0, win_before - win_after)
    raw = 103.1668 * math.exp(-0.04354 * win_drop) - 3.1669 + 1.0
    return max(0.0, min(100.0, raw))


def _std_dev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    var = sum((x - mean) ** 2 for x in values) / len(values)
    return math.sqrt(var)


def aggregate_accuracy(
    move_accuracies: list[float], win_pcts_before: list[float]
) -> float | None:
    """Combine volatility-weighted arithmetic mean and harmonic mean."""
    n = len(move_accuracies)
    if n == 0:
        return None

    weights: list[float] = []
    half = 2
    for i in range(n):
        lo = max(0, i - half + 1)
        hi = min(n, i + half)
        window = win_pcts_before[lo:hi] if win_pcts_before else [50.0]
        w = _std_dev(window)
        weights.append(max(0.5, min(12.0, w)))

    weight_sum = sum(weights)
    weighted_mean = (
        sum(a * w for a, w in zip(move_accuracies, weights)) / weight_sum
        if weight_sum > 0
        else sum(move_accuracies) / n
    )
    harmonic_mean = n / sum(1.0 / max(1.0, a) for a in move_accuracies)
    combined = 0.5 * weighted_mean + 0.5 * harmonic_mean
    return round(max(0.0, min(100.0, combined)), 1)


def _score_to_proxy_cp(eval_cp: int | None, mate_in: int | None) -> float:
    if mate_in is not None:
        if mate_in > 0:
            return MATE_PROXY_CP
        if mate_in < 0:
            return -MATE_PROXY_CP
    if eval_cp is None:
        return 0.0
    return max(-MATE_PROXY_CP, min(MATE_PROXY_CP, float(eval_cp)))


def capped_cp_loss(
    before_cp: int | None,
    before_mate: int | None,
    after_cp: int | None,
    after_mate: int | None,
    side: str,
) -> float:
    """Compute centipawn loss from mover POV, capped for stable ACPL."""
    b = _score_to_proxy_cp(before_cp, before_mate)
    a = _score_to_proxy_cp(after_cp, after_mate)
    if side == "white":
        loss = b - a
    else:
        loss = a - b
    return round(max(0.0, min(MAX_CP_LOSS, loss)), 1)
