"""Runtime wall-clock and token limit checking (D16, NFR-5, Acceptance 5)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping


def load_limits(path: str | Path) -> dict[str, Any]:
    """Load and validate limits configuration JSON."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Limits config not found: {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Limits config must be a JSON object: {file_path}")
    return data


def _resolve_wall_limit(wall_limits: Mapping[str, Any], subcommand: str) -> float | None:
    for candidate in (subcommand, subcommand.replace("-", "_"), subcommand.replace("_", "-")):
        if candidate in wall_limits:
            raw = wall_limits[candidate]
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                val = float(raw)
                if math.isfinite(val):
                    return val
    return None


def _make_warning(
    *,
    metric: str,
    observed: float | int,
    limit: float | int,
    subcommand: str,
) -> dict[str, Any]:
    return {
        "metric": metric,
        "observed": observed,
        "limit": limit,
        "subcommand": subcommand,
        "message": (
            f"Limit exceeded for {subcommand} ({metric}): "
            f"observed {observed} > limit {limit}"
        ),
    }


def check_limits(
    *,
    limits_config: Mapping[str, Any],
    subcommand: str,
    elapsed_seconds: float,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
) -> list[dict[str, Any]]:
    """Check wall-clock and optional token counts against limits_config."""
    if isinstance(elapsed_seconds, bool) or not isinstance(elapsed_seconds, (int, float)):
        raise ValueError("elapsed_seconds must be a finite number")
    elapsed = float(elapsed_seconds)
    if not math.isfinite(elapsed) or elapsed < 0.0:
        raise ValueError("elapsed_seconds must be finite and non-negative")

    warnings: list[dict[str, Any]] = []

    wall_limits = limits_config.get("wall_clock_seconds")
    if isinstance(wall_limits, Mapping):
        limit_sec = _resolve_wall_limit(wall_limits, subcommand)
        if limit_sec is not None and elapsed > limit_sec:
            warnings.append(
                _make_warning(
                    metric="wall_clock_seconds",
                    observed=elapsed,
                    limit=limit_sec,
                    subcommand=subcommand,
                )
            )

    token_limits = limits_config.get("tokens")
    if isinstance(token_limits, Mapping):
        for metric, observed_val in (
            ("input_tokens", input_tokens),
            ("output_tokens", output_tokens),
            ("total_tokens", total_tokens),
        ):
            if observed_val is None:
                continue
            if isinstance(observed_val, bool) or not isinstance(observed_val, int):
                raise ValueError(f"{metric} must be an integer")
            if observed_val < 0:
                raise ValueError(f"{metric} must be non-negative")
            raw_lim = token_limits.get(metric)
            if isinstance(raw_lim, (int, float)) and not isinstance(raw_lim, bool):
                lim_int = int(raw_lim)
                if observed_val > lim_int:
                    warnings.append(
                        _make_warning(
                            metric=metric,
                            observed=observed_val,
                            limit=lim_int,
                            subcommand=subcommand,
                        )
                    )

    return warnings
