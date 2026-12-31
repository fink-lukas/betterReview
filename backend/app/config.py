"""Configuration paths, hardware detection, and analysis presets."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "chess_review.db"
OPENINGS_DIR = DATA_DIR / "openings"
DEFAULT_ENGINE_PATH = PROJECT_ROOT / "engines" / "stockfish" / "stockfish"
FRONTEND_DIST_DIR = PROJECT_ROOT / "frontend" / "dist"

ANALYSIS_PRESETS: dict[str, dict[str, int]] = {
    "quick": {"depth": 12, "movetime_ms": 80, "multipv": 2},
    "fast": {"depth": 16, "movetime_ms": 180, "multipv": 2},
    "balanced": {"depth": 20, "movetime_ms": 450, "multipv": 2},
    "deep": {"depth": 24, "movetime_ms": 1200, "multipv": 3},
}


def resolve_analysis_preset(
    requested_preset: str | None,
    *,
    time_class: str | None = None,
    environment: str | None = None,
) -> str:
    """Resolve 'auto' to a concrete preset based on game time control and environment."""
    key = (requested_preset or "balanced").lower()
    if key != "auto":
        return key if key in ANALYSIS_PRESETS else "balanced"
    tc = (time_class or "").lower()
    env = (environment or "").lower()
    if env == "otb" or tc in ("classical", "daily", "correspondence"):
        return "deep"
    if tc == "rapid":
        return "balanced"
    if tc == "blitz":
        return "fast"
    if tc in ("bullet", "ultrabullet"):
        return "quick"
    return "balanced"


def _detect_total_ram_gb() -> float:
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return round(kb / (1024 * 1024), 1)
    except (OSError, ValueError, IndexError):
        pass
    return 16.0


def _detect_cpu_model() -> str:
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "CPU"


def detect_hardware() -> dict[str, Any]:
    cpu_threads = os.cpu_count() or 4
    recommended_threads = min(12, max(2, cpu_threads - 4))
    ram_gb = _detect_total_ram_gb()
    recommended_hash = 1024 if ram_gb >= 16 else 512 if ram_gb >= 8 else 256
    return {
        "cpu_model": _detect_cpu_model(),
        "cpu_threads": cpu_threads,
        "recommended_threads": recommended_threads,
        "ram_gb": ram_gb,
        "recommended_hash_mb": recommended_hash,
        "default_engine_path": str(DEFAULT_ENGINE_PATH),
        "default_engine_exists": DEFAULT_ENGINE_PATH.exists(),
    }


def default_settings() -> dict[str, Any]:
    hw = detect_hardware()
    return {
        "threads": hw["recommended_threads"],
        "hash_mb": hw["recommended_hash_mb"],
        "preset": "balanced",
        "custom_depth": 20,
        "engine_path": str(DEFAULT_ENGINE_PATH),
        "board_theme": "green",
        "piece_set": "cburnett",
        "board_light_color": "#eeeed2",
        "board_dark_color": "#769656",
        "sound_enabled": True,
        "my_usernames": [],
        "lichess_token": "",
        "syzygy_path": "",
        "use_lichess_tablebase": False,
        "use_lichess_explorer": False,
    }
