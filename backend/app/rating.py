"""Calibrated FIDE playing-strength estimation (single-game and multi-game)."""

from __future__ import annotations

import math
from typing import Any

# Anchor table: (accuracy_pct, fide_rating)
_ACC_ANCHORS: list[tuple[float, float]] = [
    (40.0, 580.0),
    (50.0, 860.0),
    (60.0, 1130.0),
    (65.0, 1280.0),
    (72.0, 1490.0),
    (76.0, 1640.0),
    (80.0, 1800.0),
    (83.0, 1930.0),
    (87.0, 2110.0),
    (90.0, 2270.0),
    (93.0, 2440.0),
    (96.0, 2630.0),
    (98.5, 2780.0),
]

# Anchor table: (acpl, fide_rating) — lower ACPL means higher rating
_ACPL_ANCHORS: list[tuple[float, float]] = [
    (5.0, 2780.0),
    (8.0, 2640.0),
    (12.0, 2480.0),
    (18.0, 2280.0),
    (25.0, 2090.0),
    (32.0, 1920.0),
    (40.0, 1760.0),
    (48.0, 1620.0),
    (60.0, 1440.0),
    (75.0, 1240.0),
    (95.0, 1020.0),
    (115.0, 840.0),
    (150.0, 620.0),
]


def _interp(x: float, points: list[tuple[float, float]]) -> float:
    """Piecewise linear interpolation over points sorted by ascending x."""
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            t = (x - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)
    return points[len(points) // 2][1]


def estimate_game_fide_rating(
    accuracy: float | None,
    acpl: float | None,
    blunder_rate: float = 0.0,
    avg_complexity: float = 0.0,
    non_book_moves: int = 0,
) -> int | None:
    """Estimate realistic OTB/FIDE strength from non-book accuracy, ACPL, and complexity."""
    if accuracy is None and acpl is None:
        return None
    if non_book_moves < 3:
        return None

    acc_est = _interp(accuracy, _ACC_ANCHORS) if accuracy is not None else None
    acpl_est = _interp(acpl, _ACPL_ANCHORS) if acpl is not None else None

    if acc_est is not None and acpl_est is not None:
        base = 0.55 * acc_est + 0.45 * acpl_est
    elif acc_est is not None:
        base = acc_est
    else:
        base = acpl_est  # type: ignore[assignment]

    # Complexity adjustment: sharp tactical positions (high PV gap) reward clean play,
    # while ultra-flat games apply a slight downward nudge.
    complexity_adj = max(-40.0, min(60.0, (avg_complexity - 4.5) * 10.0))

    # Modest blunder penalty beyond what's already captured by ACPL/accuracy
    blunder_pen = min(90.0, max(0.0, blunder_rate - 0.04) * 350.0)

    rating = round((base + complexity_adj - blunder_pen) / 5.0) * 5
    return int(max(600, min(2800, rating)))


def estimate_phase_fide(accuracy: float | None, acpl: float | None) -> int | None:
    """Lightweight phase FIDE estimate from phase accuracy & ACPL."""
    if accuracy is None and acpl is None:
        return None
    acc_est = _interp(accuracy, _ACC_ANCHORS) if accuracy is not None else None
    acpl_est = _interp(acpl, _ACPL_ANCHORS) if acpl is not None else None
    if acc_est is not None and acpl_est is not None:
        val = 0.6 * acc_est + 0.4 * acpl_est
    elif acc_est is not None:
        val = acc_est
    else:
        val = acpl_est  # type: ignore[assignment]
    return int(max(600, min(2800, round(val / 5.0) * 5)))


def estimate_calibrated_fide(games_metrics: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate calibrated FIDE strength and uncertainty margin across multiple games."""
    weighted_sum = 0.0
    total_weight = 0.0
    ratings: list[int] = []

    for gm in games_metrics:
        r = gm.get("est_fide")
        moves = int(gm.get("non_book_moves") or 0)
        if r is None or moves < 3:
            continue
        w = max(5.0, min(40.0, float(moves)))
        weighted_sum += r * w
        total_weight += w
        ratings.append(int(r))

    n = len(ratings)
    if n == 0 or total_weight == 0:
        return {"rating": None, "margin": None, "sample_size": 0, "confidence": "none"}

    mean_rating = weighted_sum / total_weight
    rounded = int(round(mean_rating / 5.0) * 5)
    margin = max(35, int(round(240.0 / math.sqrt(n) / 5.0) * 5))
    confidence = "high" if n >= 20 else "medium" if n >= 8 else "low"
    return {
        "rating": max(600, min(2800, rounded)),
        "margin": margin,
        "sample_size": n,
        "confidence": confidence,
    }
