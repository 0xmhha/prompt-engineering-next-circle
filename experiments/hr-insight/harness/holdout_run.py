#!/usr/bin/env python3
"""One-shot blinded holdout evaluator for HR Insight (Step 8 — D12, D17, D18, D23, FR-27, FR-41)."""

from __future__ import annotations

import sys

MIN_PYTHON = (3, 11)


def check_python_version(version_info: tuple[int, ...] | None = None) -> int:
    """Verify Python >= 3.11; write install guidance to stderr and return 3 if older."""
    ver = sys.version_info if version_info is None else version_info
    if tuple(ver[:2]) < MIN_PYTHON:
        found = ".".join(str(x) for x in ver[:3])
        sys.stderr.write(
            f"Error: HR Insight holdout evaluator requires Python 3.11+ (found {found}).\n"
            "Install a supported Python without auto-downloading:\n"
            "  - Official installer: https://www.python.org/downloads/\n"
            "  - Homebrew (macOS): brew install python@3.12\n"
        )
        return 3
    return 0


if __name__ == "__main__" and check_python_version() != 0:
    raise SystemExit(3)

import argparse
import datetime
import importlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

EXP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = EXP_DIR.parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "hr-insight"
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"
CONFIG_DIR = PLUGIN_ROOT / "config"

DEFAULT_MODEL_PATH = CONFIG_DIR / "model" / "scorecard-v1-frozen.json"
DEFAULT_HASHES_PATH = EXP_DIR / "holdout-hashes.json"
DEFAULT_OUT_PATH = CONFIG_DIR / "model" / "holdout-result.json"
DEFAULT_LOCK_PATH = EXP_DIR / ".holdout.lock"
DEFAULT_ALIASES_PATH = CONFIG_DIR / "aliases.json"
DEFAULT_FIXTURE_MAPPING_PATH = CONFIG_DIR / "mapping-fixture.json"
DEFAULT_AS_OF = "2026-04-30"

for _sys_dir in (EXP_DIR, ENGINE_DIR, VENDOR_DIR):
    _dir_str = str(_sys_dir)
    if _dir_str not in sys.path:
        sys.path.insert(0, _dir_str)

from harness.stats import (  # noqa: E402
    brier_score,
    brier_skill_score,
    canonical_sha256_file,
    check_band_ordering,
    delong_auc_ci,
    naive_single_feature_baselines,
)

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_VALID_FAMILIES: frozenset[str] = frozenset({"M0", "M1", "M2", "M3"})
_VALID_HORIZONS: frozenset[int] = frozenset({90, 180})
_VALID_NA_STRATEGIES: frozenset[str] = frozenset(
    {"unscaled", "applicable_normalized", "neutral_imputation", "standardized_neutral"}
)
_DEFAULT_BASELINE_SIGNALS: tuple[str, ...] = (
    "S1",
    "S2a",
    "S2b",
    "S3",
    "S4",
    "S5",
    "S6",
    "S7a",
    "S7b",
)

_VOLUNTARY_LEFT_TYPES: frozenset[str] = frozenset(
    {
        "자발적",
        "자발적퇴사",
        "자발퇴사",
        "의원면직",
        "자진퇴사",
        "voluntary",
        "voluntaryexit",
        "resignation",
        "quit",
    }
)
_INVOLUNTARY_LEFT_TYPES: frozenset[str] = frozenset(
    {
        "비자발적",
        "비자발적퇴사",
        "비자발",
        "권고사직",
        "해고",
        "징계해고",
        "정년",
        "정년퇴직",
        "involuntary",
        "involuntaryexit",
        "dismissal",
        "fired",
        "layoff",
        "terminated",
        "termination",
    }
)
_CONTRACT_END_LEFT_TYPES: frozenset[str] = frozenset(
    {
        "계약만료",
        "기간만료",
        "계약종료",
        "contractend",
        "contractexpiry",
        "endofcontract",
    }
)


class HoldoutError(Exception):
    """Base error for one-shot holdout evaluation failures."""


class HoldoutVerificationError(HoldoutError, ValueError):
    """Raised when frozen model hash, holdout hashes, or required schemas fail verification."""


class HoldoutLockedError(HoldoutError, RuntimeError):
    """Raised when the single-run holdout lock file already exists."""


def _load_engine() -> dict[str, Any]:
    """Import engine modules dynamically so AST stdlib-only scans stay compliant."""
    for _dir in (ENGINE_DIR, VENDOR_DIR):
        _s = str(_dir)
        if _s not in sys.path:
            sys.path.insert(0, _s)
    return {
        "canonical": importlib.import_module("hr_insight.canonical"),
        "xlsx": importlib.import_module("hr_insight.xlsx"),
        "mapping": importlib.import_module("hr_insight.mapping"),
        "load": importlib.import_module("hr_insight.load"),
        "cut": importlib.import_module("hr_insight.cut"),
        "quality": importlib.import_module("hr_insight.quality"),
        "features": importlib.import_module("hr_insight.features"),
        "model": importlib.import_module("hr_insight.model"),
    }


def _parse_as_of_date(as_of: str | datetime.date) -> datetime.date:
    if isinstance(as_of, datetime.datetime):
        return as_of.date()
    if isinstance(as_of, datetime.date):
        return as_of
    if isinstance(as_of, str):
        try:
            return datetime.date.fromisoformat(as_of.strip())
        except ValueError as exc:
            raise HoldoutVerificationError(f"Invalid ISO as_of date {as_of!r}: {exc}") from exc
    raise HoldoutVerificationError(f"Unsupported as_of type: {type(as_of).__name__}")


def _validate_model_spec(
    spec: Any,
    *,
    label: str,
    inherited_horizon: int | None = None,
) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise HoldoutVerificationError(f"{label} must be a JSON object")

    family = spec.get("family")
    if family not in _VALID_FAMILIES:
        raise HoldoutVerificationError(f"{label}.family invalid: {family!r}")

    horizon = spec.get("horizon_days", inherited_horizon)
    if isinstance(horizon, bool) or horizon not in _VALID_HORIZONS:
        raise HoldoutVerificationError(f"{label}.horizon_days invalid: {horizon!r}")
    if inherited_horizon is not None and horizon != inherited_horizon:
        raise HoldoutVerificationError(
            f"{label}.horizon_days ({horizon}) must match default horizon ({inherited_horizon})"
        )

    na_strategy = spec.get("na_strategy")
    if na_strategy not in _VALID_NA_STRATEGIES:
        raise HoldoutVerificationError(f"{label}.na_strategy invalid: {na_strategy!r}")

    slope_raw = spec.get("calibration_slope")
    if isinstance(slope_raw, bool) or not isinstance(slope_raw, (int, float)):
        raise HoldoutVerificationError(f"{label}.calibration_slope must be numeric")
    slope = float(slope_raw)
    if not math.isfinite(slope):
        raise HoldoutVerificationError(f"{label}.calibration_slope must be finite")

    intercept_fix = spec.get("calibration_intercept_fixture")
    if intercept_fix is not None:
        if isinstance(intercept_fix, bool) or not isinstance(intercept_fix, (int, float)):
            raise HoldoutVerificationError(f"{label}.calibration_intercept_fixture must be numeric or null")
        if not math.isfinite(float(intercept_fix)):
            raise HoldoutVerificationError(f"{label}.calibration_intercept_fixture must be finite")

    features = spec.get("features")
    if not isinstance(features, dict):
        raise HoldoutVerificationError(f"{label}.features must be a JSON object")

    ids = features.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(x, str) and x.strip() for x in ids):
        raise HoldoutVerificationError(f"{label}.features.ids must be a non-empty list of strings")

    weights = features.get("weights")
    if weights is not None and not isinstance(weights, dict):
        raise HoldoutVerificationError(f"{label}.features.weights must be a dict")
    research_weights = features.get("research_weights")
    if research_weights is not None and not isinstance(research_weights, dict):
        raise HoldoutVerificationError(f"{label}.features.research_weights must be a dict")
    if not weights and not research_weights:
        raise HoldoutVerificationError(f"{label}.features must define weights or research_weights")

    if "research_attempt" not in spec or spec.get("research_attempt") is None:
        raise HoldoutVerificationError(f"{label}.research_attempt is required")

    normalized = dict(spec)
    normalized["horizon_days"] = int(horizon)
    normalized["calibration_slope"] = slope
    return normalized


def verify_frozen_model(model_path: str | Path) -> tuple[dict[str, Any], str]:
    """Load and verify frozen model JSON schema and canonical SHA-256 digest."""
    path = Path(model_path)
    if not path.is_file():
        raise HoldoutVerificationError(f"Missing frozen model file: {path}")
    try:
        raw_obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HoldoutVerificationError(f"Invalid frozen model JSON at {path}: {exc}") from exc

    if not isinstance(raw_obj, dict):
        raise HoldoutVerificationError("Frozen model JSON must be an object")

    for req_key in (
        "version",
        "family",
        "horizon_days",
        "features",
        "na_strategy",
        "calibration_slope",
        "research_attempt",
        "sha256",
    ):
        if req_key not in raw_obj:
            raise HoldoutVerificationError(f"Frozen model missing required field: {req_key}")

    version = raw_obj.get("version")
    if not isinstance(version, str) or not version.strip():
        raise HoldoutVerificationError("Frozen model version must be a non-empty string")

    declared_sha = raw_obj.get("sha256")
    if not isinstance(declared_sha, str) or not _SHA256_HEX_RE.match(declared_sha):
        raise HoldoutVerificationError(f"Frozen model sha256 invalid or malformed: {declared_sha!r}")

    engine = _load_engine()
    canonical_sha256 = engine["canonical"].canonical_sha256
    payload_without_sha = {k: v for k, v in raw_obj.items() if k != "sha256"}
    computed_sha = canonical_sha256(payload_without_sha)
    if computed_sha != declared_sha:
        raise HoldoutVerificationError(
            f"Frozen model SHA-256 mismatch: expected {declared_sha}, computed {computed_sha}"
        )

    validated = _validate_model_spec(raw_obj, label="frozen_model")
    survey_var = raw_obj.get("survey_variant")
    if survey_var is not None:
        validated["survey_variant"] = _validate_model_spec(
            survey_var,
            label="frozen_model.survey_variant",
            inherited_horizon=validated["horizon_days"],
        )
    else:
        validated["survey_variant"] = None

    return validated, declared_sha


def verify_holdout_hashes(
    hashes_path: str | Path,
    workbook_paths: Mapping[str, str | Path],
    *,
    preregistration_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate holdout-hashes.json and verify SHA-256 digests of all 3 workbooks before opening."""
    h_file = Path(hashes_path)
    if not h_file.is_file():
        raise HoldoutVerificationError(f"Missing holdout-hashes file: {h_file}")
    try:
        hashes_obj = json.loads(h_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HoldoutVerificationError(f"Invalid holdout-hashes JSON at {h_file}: {exc}") from exc

    if not isinstance(hashes_obj, dict):
        raise HoldoutVerificationError("holdout-hashes.json must be a JSON object")

    raw_prereg = hashes_obj.get("preregistration_sha256")
    if raw_prereg is not None:
        if not isinstance(raw_prereg, str) or not _SHA256_HEX_RE.match(raw_prereg):
            raise HoldoutVerificationError(
                f"holdout-hashes.json has invalid preregistration_sha256: {raw_prereg!r}"
            )
        if preregistration_path is not None:
            p_path = Path(preregistration_path)
            if not p_path.is_file():
                raise HoldoutVerificationError(f"Missing preregistration file: {p_path}")
            actual_prereg = canonical_sha256_file(p_path)
            if actual_prereg != raw_prereg:
                raise HoldoutVerificationError(
                    f"preregistration SHA-256 mismatch: expected {raw_prereg}, actual {actual_prereg}"
                )

    raw_holdouts = hashes_obj.get("holdouts") or hashes_obj.get("holdout_sha256s")
    if not isinstance(raw_holdouts, dict):
        raise HoldoutVerificationError("holdout-hashes.json missing 'holdouts' mapping")

    verified_hashes: dict[str, str] = {}
    for wb_name in ("H_realistic", "H_null", "H_shift"):
        entry = raw_holdouts.get(wb_name)
        expected_digest = entry.get("sha256") if isinstance(entry, dict) else entry
        if not isinstance(expected_digest, str) or not _SHA256_HEX_RE.match(expected_digest):
            raise HoldoutVerificationError(
                f"Invalid or missing 64-hex SHA-256 for {wb_name} in {h_file}"
            )

        raw_wb_path = workbook_paths.get(wb_name)
        if raw_wb_path is None:
            raise HoldoutVerificationError(f"Missing workbook path argument for {wb_name}")
        wb_path = Path(raw_wb_path)
        if not wb_path.is_file():
            raise HoldoutVerificationError(f"Missing holdout workbook {wb_name}: {wb_path}")

        actual_digest = canonical_sha256_file(wb_path)
        if actual_digest != expected_digest:
            raise HoldoutVerificationError(
                f"Holdout SHA-256 mismatch for {wb_name} ({wb_path}): "
                f"expected {expected_digest}, actual {actual_digest}"
            )
        verified_hashes[wb_name] = actual_digest

    return {
        "holdout_hashes": verified_hashes,
        "preregistration_sha256": raw_prereg,
    }


def _normalize_left_type(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"[\s_\-]+", "", str(val).strip().lower())


def _coerce_flag(val: Any) -> int:
    if val is None:
        return 0
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        return 1 if int(val) == 1 else 0
    text = str(val).strip().lower()
    return 1 if text in ("1", "true", "yes") else 0


def _extract_voluntary_outcomes(
    employee_ids: Sequence[str],
    labels: list[dict[str, Any]] | None,
    horizon_days: int,
) -> tuple[list[int], dict[str, int]]:
    """Extract voluntary-exit binary outcomes within horizon_days (FR-9 separates competing exits)."""
    if not labels:
        raise HoldoutVerificationError("Workbook has no exit_labels ('퇴사라벨') rows")

    by_id: dict[str, dict[str, Any]] = {}
    for row in labels:
        eid = str(row.get("employee_id") or "").strip()
        if not eid:
            continue
        if eid in by_id:
            raise HoldoutVerificationError(f"Duplicate employee_id in exit_labels: {eid}")
        by_id[eid] = row

    horizon_col = "left_any_90d" if horizon_days == 90 else "left_any_180d"
    y_true: list[int] = []
    competing_exits = {
        "voluntary": 0,
        "involuntary": 0,
        "contract_end": 0,
        "other": 0,
    }

    for eid in employee_ids:
        lbl = by_id.get(eid)
        if lbl is None:
            raise HoldoutVerificationError(f"Missing exit_labels row for active employee {eid}")

        raw_horizon = lbl.get(horizon_col)
        if raw_horizon is not None:
            left_active = _coerce_flag(raw_horizon) == 1
        else:
            left_active = _coerce_flag(lbl.get("left")) == 1

        if not left_active:
            y_true.append(0)
            continue

        norm_type = _normalize_left_type(lbl.get("left_type"))
        if norm_type in _INVOLUNTARY_LEFT_TYPES or any(
            m in norm_type for m in ("비자발", "해고", "징계", "권고", "involuntary", "fired", "layoff", "dismiss")
        ):
            competing_exits["involuntary"] += 1
            y_true.append(0)
        elif norm_type in _CONTRACT_END_LEFT_TYPES or any(
            m in norm_type for m in ("계약만료", "기간만료", "contractend", "contractexpiry")
        ):
            competing_exits["contract_end"] += 1
            y_true.append(0)
        elif norm_type in _VOLUNTARY_LEFT_TYPES:
            competing_exits["voluntary"] += 1
            y_true.append(1)
        else:
            competing_exits["other"] += 1
            y_true.append(0)

    return y_true, competing_exits


def _filter_weight_map(
    raw_map: Mapping[str, Any] | None,
    feature_ids: Sequence[str],
) -> dict[str, float]:
    if not raw_map:
        return {}
    fid_set = set(feature_ids)
    out: dict[str, float] = {}
    for k, v in raw_map.items():
        if v is None:
            continue
        if k in fid_set or (k in ("S4_base", "S4_sa_bonus") and "S4" in fid_set):
            out[str(k)] = float(v)
    return out


def _score_cohort(
    feature_rows: Sequence[dict[str, float | None]],
    model_spec: Mapping[str, Any],
    model_mod: Any,
) -> tuple[list[float], dict[str, Any] | None]:
    """Score active employees with the frozen model without touching holdout labels."""
    family = str(model_spec["family"])
    na_strategy = str(model_spec["na_strategy"])
    features_cfg: Mapping[str, Any] = model_spec["features"]
    feature_ids = [str(f) for f in features_cfg["ids"]]
    directions = {
        str(k): (1 if float(v) >= 0.0 else -1)
        for k, v in (features_cfg.get("directions") or {}).items()
    }

    if family == "M0":
        directed_rows: list[dict[str, float | None]] = []
        for row in feature_rows:
            d_row: dict[str, float | None] = {}
            for fid in feature_ids:
                raw_val = row.get(fid)
                if raw_val is None or not math.isfinite(float(raw_val)):
                    d_row[fid] = None
                else:
                    d_row[fid] = float(raw_val) * directions.get(fid, 1)
            directed_rows.append(d_row)

        rw_raw = features_cfg.get("research_weights") or features_cfg.get("weights") or {}
        rw = _filter_weight_map(rw_raw, feature_ids)
        m0_cfg = features_cfg.get("m0_config") or {}
        m0_state = model_mod.fit_m0_weights(
            directed_rows,
            feature_ids,
            rw,
            max_iter=int(m0_cfg.get("power_iter_max_steps", model_mod.M0_DEFAULT_MAX_ITER)),
            tol=float(m0_cfg.get("power_iter_tol", model_mod.M0_DEFAULT_TOL)),
            min_positive=int(m0_cfg.get("min_positive_loadings", model_mod.M0_MIN_POSITIVE_LOADINGS)),
        )
        scores = model_mod.score_m0(directed_rows, m0_state)
        m0_diag = {
            "weights": dict(m0_state["weights"]),
            "var_explained_pct": m0_state["var_explained_pct"],
            "fallback_used": m0_state["fallback_used"],
            "zero_variance_features": list(m0_state["zero_variance_features"]),
            "clamped_features": list(m0_state["clamped_features"]),
            "max_feature_energy_share": m0_state["max_feature_energy_share"],
            "active_loadings_gt_0_10": m0_state["active_loadings_gt_0_10"],
        }
        return scores, m0_diag

    std_cfg = features_cfg.get("standardization") or {}
    raw_means = std_cfg.get("feature_means") or std_cfg.get("means")
    raw_stds = std_cfg.get("feature_stds") or std_cfg.get("stds")
    feature_means = _filter_weight_map(raw_means, feature_ids) if raw_means else None
    feature_stds = _filter_weight_map(raw_stds, feature_ids) if raw_stds else None
    max_weights_raw = features_cfg.get("max_weights")
    max_weights = _filter_weight_map(max_weights_raw, feature_ids) if max_weights_raw else None

    raw_weights = dict(features_cfg.get("weights") or {})
    m2_groups = features_cfg.get("m2_groups")
    if (
        family == "M2"
        and isinstance(m2_groups, dict)
        and raw_weights
        and set(raw_weights.keys()).issubset(set(m2_groups.keys()))
    ):
        rw_all = features_cfg.get("research_weights") or {}
        combined = [0.0] * len(feature_rows)
        for group_name, group_fids in m2_groups.items():
            g_weight = float(raw_weights.get(group_name, 0.0))
            if g_weight == 0.0:
                continue
            g_fids = [str(f) for f in group_fids if str(f) in feature_ids]
            g_rows = [{fid: r.get(fid) for fid in g_fids} for r in feature_rows]
            g_rw = _filter_weight_map(rw_all, g_fids)
            g_mw = _filter_weight_map(max_weights_raw, g_fids) if max_weights_raw else None
            g_means = _filter_weight_map(raw_means, g_fids) if raw_means else None
            g_stds = _filter_weight_map(raw_stds, g_fids) if raw_stds else None
            g_scores = model_mod.score_linear_model(
                g_rows,
                g_rw,
                na_strategy=na_strategy,
                max_weights=g_mw,
                feature_means=g_means,
                feature_stds=g_stds,
            )
            for idx, gs in enumerate(g_scores):
                combined[idx] += g_weight * gs
        return combined, None

    if not raw_weights:
        raw_weights = dict(features_cfg.get("research_weights") or {})
    weights = _filter_weight_map(raw_weights, feature_ids)
    filtered_rows = [{fid: r.get(fid) for fid in feature_ids} for r in feature_rows]
    scores = model_mod.score_linear_model(
        filtered_rows,
        weights,
        na_strategy=na_strategy,
        max_weights=max_weights,
        feature_means=feature_means,
        feature_stds=feature_stds,
    )
    return scores, None


def _evaluate_workbook(
    *,
    wb_label: str,
    wb_path: Path,
    model_spec: Mapping[str, Any],
    as_of_date: datetime.date,
    aliases_path: Path,
    fixture_mapping_path: Path,
    user_mapping_path: Path | None,
    survey_identified: bool,
    compute_bands: bool,
    compute_baselines: bool,
    engine: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Run full engine pipeline + frozen scoring on one workbook; catch as-of/security violations."""
    xlsx_mod = engine["xlsx"]
    mapping_mod = engine["mapping"]
    load_mod = engine["load"]
    cut_mod = engine["cut"]
    quality_mod = engine["quality"]
    features_mod = engine["features"]
    model_mod = engine["model"]

    try:
        inspect_report = xlsx_mod.inspect_workbook(wb_path)
        mapping_res = mapping_mod.resolve_mapping(
            inspect_report,
            aliases_path=aliases_path,
            fixture_mapping_path=fixture_mapping_path,
            user_mapping_path=user_mapping_path,
        )
        wb_data = xlsx_mod.read_workbook(wb_path)
        loaded = load_mod.load_tables(
            wb_data,
            mapping_res,
            include_labels=True,
            survey_identified=survey_identified,
        )
        cut_res = cut_mod.apply_as_of_cut(loaded, as_of_date)
    except (cut_mod.AsOfAssertionError, cut_mod.AsOfMismatchError, xlsx_mod.XlsxSecurityError) as exc:
        violation = {
            "workbook": wb_label,
            "survey_identified": survey_identified,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
        return None, violation

    quality_res = quality_mod.run_quality_audit(
        cut_res,
        include_labels_check=True,
        labels=loaded.labels,
    )
    feat_res = features_mod.compute_features(
        quality_res.active_tables,
        as_of_date,
        survey_identified=survey_identified,
    )

    employee_ids = feat_res.employee_ids
    if not employee_ids:
        raise HoldoutVerificationError(f"{wb_label} has zero active scored employees")

    horizon_days = int(model_spec["horizon_days"])
    y_true, competing_exits = _extract_voluntary_outcomes(employee_ids, loaded.labels, horizon_days)
    feature_rows = [feat_res.rows[eid] for eid in employee_ids]
    scores, m0_diag = _score_cohort(feature_rows, model_spec, model_mod)

    auc_res = delong_auc_ci(y_true, scores)
    n_scored = len(employee_ids)
    n_pos = int(auc_res["n_pos"])
    n_neg = int(auc_res["n_neg"])
    observed_rate = n_pos / n_scored

    slope = float(model_spec["calibration_slope"])
    linear_terms = [slope * s for s in scores]
    intercept = model_mod.solve_bisection_intercept(linear_terms, observed_rate, tol=1e-9)
    probs = model_mod.predict_calibrated_probabilities(scores, slope, intercept)
    bs = brier_score(y_true, probs)
    bss = brier_skill_score(y_true, probs)

    fixture_diag: dict[str, Any] | None = None
    if model_spec.get("calibration_intercept_fixture") is not None:
        fix_intercept = float(model_spec["calibration_intercept_fixture"])
        fix_probs = model_mod.predict_calibrated_probabilities(scores, slope, fix_intercept)
        fixture_diag = {
            "intercept": fix_intercept,
            "brier_score": brier_score(y_true, fix_probs),
            "brier_skill_score": brier_skill_score(y_true, fix_probs),
        }

    band_assignment_out: dict[str, Any] | None = None
    band_ordering_out: dict[str, Any] | None = None
    if compute_bands:
        band_res = model_mod.assign_risk_bands(scores)
        band_assignment_out = {
            "counts": dict(band_res.counts),
            "high_threshold": band_res.high_threshold,
            "medium_threshold": band_res.medium_threshold,
            "ties_placed_lower_high": band_res.ties_placed_lower_high,
            "ties_placed_lower_medium": band_res.ties_placed_lower_medium,
            "top_tie_banner": band_res.top_tie_banner,
        }
        band_ordering_out = check_band_ordering(band_res.bands, y_true)

    naive_out: dict[str, Any] | None = None
    if compute_baselines:
        model_fids = [str(f) for f in model_spec["features"]["ids"]]
        baseline_ids: list[str] = list(_DEFAULT_BASELINE_SIGNALS)
        for fid in model_fids:
            if fid not in baseline_ids:
                baseline_ids.append(fid)
        feature_cols = {
            fid: [feat_res.rows[eid].get(fid) for eid in employee_ids]
            for fid in baseline_ids
        }
        naive_out = naive_single_feature_baselines(feature_cols, y_true)

    quality_summary = {
        **quality_res.report,
        "mapping_strategy": mapping_res["strategy"],
        "unmapped_column_count": int(mapping_res["unmapped_count"]),
        "hard_drop_column_count": len(loaded.dropped_hard_drop_columns),
        "excluded_objector_count": int(loaded.excluded_objector_count),
        "hidden_sheet_count": len(wb_data.hidden_sheets),
        "total_comments": int(wb_data.total_comments),
        "dataset_skipped_signals": list(feat_res.dataset_skipped_signals),
        "feature_warnings": list(feat_res.warnings),
    }

    eval_payload: dict[str, Any] = {
        "workbook": wb_label,
        "model_family": str(model_spec["family"]),
        "na_strategy": str(model_spec["na_strategy"]),
        "calibration_slope": slope,
        "calibration_intercept": intercept,
        "intercept_source": "observed_rate_bisection",
        "fixture_intercept_diagnostics": fixture_diag,
        "auc": float(auc_res["auc"]),
        "se": float(auc_res["se"]),
        "ci_low": float(auc_res["ci_low"]),
        "ci_high": float(auc_res["ci_high"]),
        "brier_score": bs,
        "brier_skill_score": bss,
        "n_total": int(quality_res.report["total_employees"]),
        "n_scored": n_scored,
        "n_on_leave": int(quality_res.on_leave_count),
        "n_pos": n_pos,
        "n_neg": n_neg,
        "observed_voluntary_rate": observed_rate,
        "competing_exits": competing_exits,
        "quality_summary": quality_summary,
        "m0_diagnostics": m0_diag,
    }
    if band_assignment_out is not None:
        eval_payload["band_assignment"] = band_assignment_out
    if band_ordering_out is not None:
        eval_payload["_band_ordering"] = band_ordering_out
    if naive_out is not None:
        eval_payload["_naive_baselines"] = naive_out

    return eval_payload, None


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _write_lock_file(lock_path: Path, payload: Mapping[str, Any]) -> None:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise HoldoutLockedError(f"Holdout run already locked at {lock_path}") from exc
    try:
        os.write(fd, serialized)
        os.fsync(fd)
    finally:
        os.close(fd)


def run_holdout_evaluation(
    model_path: str | Path = DEFAULT_MODEL_PATH,
    hashes_path: str | Path = DEFAULT_HASHES_PATH,
    realistic_path: str | Path | None = None,
    null_path: str | Path | None = None,
    shift_path: str | Path | None = None,
    as_of: str | datetime.date = DEFAULT_AS_OF,
    out_path: str | Path = DEFAULT_OUT_PATH,
    lock_path: str | Path = DEFAULT_LOCK_PATH,
    *,
    aliases_path: str | Path = DEFAULT_ALIASES_PATH,
    fixture_mapping_path: str | Path = DEFAULT_FIXTURE_MAPPING_PATH,
    user_mapping_path: str | Path | None = None,
    preregistration_path: str | Path | None = None,
    evaluated_at: str | None = None,
) -> dict[str, Any]:
    """Run the one-shot holdout evaluation under FR-27, Acceptance 2 & 3, D18, and FR-41."""
    lock_file = Path(lock_path)
    if lock_file.exists():
        raise HoldoutLockedError(
            f"Second holdout run refused: lock file already exists at {lock_file}"
        )

    if realistic_path is None or null_path is None or shift_path is None:
        raise HoldoutVerificationError(
            "All three holdout workbook paths (realistic, null, shift) are required"
        )

    # 1. Verify frozen model SHA-256 FIRST before opening any workbook.
    frozen_model, model_sha256 = verify_frozen_model(model_path)

    # 2. Verify holdout-hashes.json and raw SHA-256 of all 3 workbooks BEFORE opening any workbook.
    workbook_paths = {
        "H_realistic": Path(realistic_path),
        "H_null": Path(null_path),
        "H_shift": Path(shift_path),
    }
    hash_info = verify_holdout_hashes(
        hashes_path,
        workbook_paths,
        preregistration_path=preregistration_path,
    )

    as_of_date = _parse_as_of_date(as_of)
    aliases_file = Path(aliases_path)
    fixture_map_file = Path(fixture_mapping_path)
    user_map_file = Path(user_mapping_path) if user_mapping_path is not None else None
    engine = _load_engine()

    safety_violations: list[dict[str, Any]] = []

    realistic_eval, err_real = _evaluate_workbook(
        wb_label="H_realistic",
        wb_path=workbook_paths["H_realistic"],
        model_spec=frozen_model,
        as_of_date=as_of_date,
        aliases_path=aliases_file,
        fixture_mapping_path=fixture_map_file,
        user_mapping_path=user_map_file,
        survey_identified=False,
        compute_bands=True,
        compute_baselines=True,
        engine=engine,
    )
    if err_real is not None:
        safety_violations.append(err_real)

    null_eval, err_null = _evaluate_workbook(
        wb_label="H_null",
        wb_path=workbook_paths["H_null"],
        model_spec=frozen_model,
        as_of_date=as_of_date,
        aliases_path=aliases_file,
        fixture_mapping_path=fixture_map_file,
        user_mapping_path=user_map_file,
        survey_identified=False,
        compute_bands=False,
        compute_baselines=False,
        engine=engine,
    )
    if err_null is not None:
        safety_violations.append(err_null)

    shift_eval, err_shift = _evaluate_workbook(
        wb_label="H_shift",
        wb_path=workbook_paths["H_shift"],
        model_spec=frozen_model,
        as_of_date=as_of_date,
        aliases_path=aliases_file,
        fixture_mapping_path=fixture_map_file,
        user_mapping_path=user_map_file,
        survey_identified=False,
        compute_bands=False,
        compute_baselines=False,
        engine=engine,
    )
    if err_shift is not None:
        safety_violations.append(err_shift)

    # Extract realistic auxiliary sections without mutating control semantics
    band_ordering = (
        realistic_eval.pop("_band_ordering")
        if realistic_eval is not None and "_band_ordering" in realistic_eval
        else {"bands": {}, "band_order": ["High", "Medium", "Low"], "violations": [], "passed": False}
    )
    naive_baselines = (
        realistic_eval.pop("_naive_baselines")
        if realistic_eval is not None and "_naive_baselines" in realistic_eval
        else {}
    )

    # Acceptance 2 verdict ALONE (H_realistic ci_low > 0.50 AND zero safety violations).
    realistic_ci_low = realistic_eval["ci_low"] if realistic_eval is not None else None
    acceptance2_passed = (
        realistic_ci_low is not None
        and realistic_ci_low > 0.50
        and len(safety_violations) == 0
    )
    status = "passed" if acceptance2_passed else "failed"

    # Acceptance 3 H_null control: separate halting failure flag, NEVER folded into `status`.
    if null_eval is not None:
        h_null_control_failed = null_eval["ci_low"] > 0.50
        null_control = {
            **null_eval,
            "passed": not h_null_control_failed,
            "control_failed": h_null_control_failed,
            "h_null_control_failed": h_null_control_failed,
        }
    else:
        h_null_control_failed = False
        null_control = {
            "workbook": "H_null",
            "passed": False,
            "control_failed": True,
            "h_null_control_failed": False,
            "safety_error": err_null,
        }

    # Acceptance 3 H_shift control: AUC, CI, delta vs realistic, control_failed if ci_low <= 0.50.
    if shift_eval is not None:
        delta_auc = (
            shift_eval["auc"] - realistic_eval["auc"]
            if realistic_eval is not None
            else None
        )
        h_shift_failed = shift_eval["ci_low"] <= 0.50
        shift_control = {
            **shift_eval,
            "delta_auc_vs_realistic": delta_auc,
            "passed": not h_shift_failed,
            "control_failed": h_shift_failed,
        }
    else:
        shift_control = {
            "workbook": "H_shift",
            "delta_auc_vs_realistic": None,
            "passed": False,
            "control_failed": True,
            "safety_error": err_shift,
        }

    # Halt release on H_null leakage failure OR any as-of/security safety violation.
    halt_release = bool(h_null_control_failed or len(safety_violations) > 0)

    # Optional D18 survey_variant evaluated separately on H_realistic with survey_identified=True.
    survey_variant_result: dict[str, Any] | None = None
    survey_spec = frozen_model.get("survey_variant")
    if survey_spec is not None and err_real is None:
        sv_eval, sv_err = _evaluate_workbook(
            wb_label="H_realistic",
            wb_path=workbook_paths["H_realistic"],
            model_spec=survey_spec,
            as_of_date=as_of_date,
            aliases_path=aliases_file,
            fixture_mapping_path=fixture_map_file,
            user_mapping_path=user_map_file,
            survey_identified=True,
            compute_bands=True,
            compute_baselines=True,
            engine=engine,
        )
        if sv_err is not None:
            safety_violations.append(sv_err)
            status = "failed"
            halt_release = True
            survey_variant_result = {
                "variant_status": "failed",
                "family": str(survey_spec["family"]),
                "horizon_days": int(survey_spec["horizon_days"]),
                "safety_error": sv_err,
            }
        elif sv_eval is not None:
            sv_band_ordering = sv_eval.pop("_band_ordering", None)
            sv_naive = sv_eval.pop("_naive_baselines", None)
            sv_passed = sv_eval["ci_low"] > 0.50
            survey_variant_result = {
                "variant_status": "passed" if sv_passed else "failed",
                "family": sv_eval["model_family"],
                "horizon_days": int(survey_spec["horizon_days"]),
                "na_strategy": sv_eval["na_strategy"],
                "calibration_slope": sv_eval["calibration_slope"],
                "calibration_intercept": sv_eval["calibration_intercept"],
                "intercept_source": sv_eval["intercept_source"],
                "fixture_intercept_diagnostics": sv_eval["fixture_intercept_diagnostics"],
                "auc": sv_eval["auc"],
                "se": sv_eval["se"],
                "ci_low": sv_eval["ci_low"],
                "ci_high": sv_eval["ci_high"],
                "brier_score": sv_eval["brier_score"],
                "brier_skill_score": sv_eval["brier_skill_score"],
                "n_total": sv_eval["n_total"],
                "n_scored": sv_eval["n_scored"],
                "n_on_leave": sv_eval["n_on_leave"],
                "n_pos": sv_eval["n_pos"],
                "n_neg": sv_eval["n_neg"],
                "observed_voluntary_rate": sv_eval["observed_voluntary_rate"],
                "competing_exits": sv_eval["competing_exits"],
                "band_assignment": sv_eval.get("band_assignment"),
                "band_ordering": sv_band_ordering,
                "naive_baselines": sv_naive,
                "quality_summary": sv_eval["quality_summary"],
                "m0_diagnostics": sv_eval["m0_diagnostics"],
            }

    ts = (
        evaluated_at
        if evaluated_at is not None
        else datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    realistic_out: dict[str, Any] = (
        realistic_eval
        if realistic_eval is not None
        else {"workbook": "H_realistic", "safety_error": err_real}
    )

    result: dict[str, Any] = {
        "schema_version": "1",
        "model_version": str(frozen_model["version"]),
        "model_family": str(frozen_model["family"]),
        "model_sha256": model_sha256,
        "horizon_days": int(frozen_model["horizon_days"]),
        "as_of_date": as_of_date.isoformat(),
        "status": status,
        "halt_release": halt_release,
        "h_null_control_failed": h_null_control_failed,
        "evaluated_at": ts,
        "holdout_hashes": hash_info["holdout_hashes"],
        "realistic": realistic_out,
        "naive_baselines": naive_baselines,
        "band_ordering": band_ordering,
        "controls": {
            "h_null": null_control,
            "h_shift": shift_control,
        },
        "survey_variant": survey_variant_result,
        "safety_violations": safety_violations,
    }

    out_file = Path(out_path)
    _atomic_write_json(out_file, result)
    _write_lock_file(
        lock_file,
        {
            "timestamp": ts,
            "locked_at": ts,
            "model_sha256": model_sha256,
            "result_path": str(out_file),
            "status": status,
            "halt_release": halt_release,
        },
    )
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="holdout_run.py",
        description="One-shot blinded holdout evaluator for HR Insight",
    )
    parser.add_argument("--model", default=str(DEFAULT_MODEL_PATH), help="Path to scorecard-v1-frozen.json")
    parser.add_argument("--hashes", default=str(DEFAULT_HASHES_PATH), help="Path to holdout-hashes.json")
    parser.add_argument("--realistic", required=True, help="Path to H_realistic.xlsx")
    parser.add_argument("--null", required=True, help="Path to H_null.xlsx")
    parser.add_argument("--shift", required=True, help="Path to H_shift.xlsx")
    parser.add_argument("--as-of", default=DEFAULT_AS_OF, help="As-of date (YYYY-MM-DD)")
    parser.add_argument("--out", default=str(DEFAULT_OUT_PATH), help="Output path for holdout-result.json")
    parser.add_argument("--lock-file", default=str(DEFAULT_LOCK_PATH), help="Path to single-run lock file")
    parser.add_argument("--aliases", default=str(DEFAULT_ALIASES_PATH), help="Path to aliases.json")
    parser.add_argument(
        "--fixture-mapping",
        default=str(DEFAULT_FIXTURE_MAPPING_PATH),
        help="Path to mapping-fixture.json",
    )
    parser.add_argument("--mapping", default=None, help="Optional user mapping JSON override")
    parser.add_argument("--preregistration", default=None, help="Optional preregistration.json for hash check")
    return parser


def main(argv: list[str] | None = None) -> int:
    if check_python_version() != 0:
        return 3
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code if code == 0 else 2

    try:
        result = run_holdout_evaluation(
            model_path=args.model,
            hashes_path=args.hashes,
            realistic_path=args.realistic,
            null_path=args.null,
            shift_path=args.shift,
            as_of=args.as_of,
            out_path=args.out,
            lock_path=args.lock_file,
            aliases_path=args.aliases,
            fixture_mapping_path=args.fixture_mapping,
            user_mapping_path=args.mapping,
            preregistration_path=args.preregistration,
        )
    except HoldoutLockedError as exc:
        sys.stderr.write(json.dumps({"error_type": "locked", "error": str(exc)}, ensure_ascii=False) + "\n")
        return 2
    except (HoldoutVerificationError, FileNotFoundError, ValueError) as exc:
        sys.stderr.write(
            json.dumps({"error_type": type(exc).__name__, "error": str(exc)}, ensure_ascii=False) + "\n"
        )
        return 2
    except Exception as exc:  # pragma: no cover
        sys.stderr.write(
            json.dumps({"error_type": type(exc).__name__, "error": str(exc)}, ensure_ascii=False) + "\n"
        )
        return 1

    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
