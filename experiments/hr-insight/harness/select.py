#!/usr/bin/env python3
"""Pre-registered nested CV selector and model freezer for HR Insight (Step 6b — FR-17..FR-21)."""

from __future__ import annotations

import sys

MIN_PYTHON = (3, 11)


def check_python_version(version_info: tuple[int, ...] | None = None) -> int:
    """Verify Python >= 3.11; print install guidance to stderr and return 3 if older."""
    ver = sys.version_info if version_info is None else version_info
    if tuple(ver[:2]) < MIN_PYTHON:
        found = ".".join(str(x) for x in ver[:3])
        sys.stderr.write(
            f"Error: HR Insight model selector requires Python 3.11+ (found {found}).\n"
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
import json
import math
import os
import re
import statistics
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

EXP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = EXP_DIR.parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "hr-insight"
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"
CONFIG_DIR = PLUGIN_ROOT / "config"

DEFAULT_PREREG_PATH = EXP_DIR / "preregistration.json"
DEFAULT_HASHES_PATH = EXP_DIR / "holdout-hashes.json"
DEFAULT_LOG_PATH = EXP_DIR / "experiments.jsonl"
DEFAULT_ALIASES_PATH = CONFIG_DIR / "aliases.json"
DEFAULT_FIXTURE_MAPPING_PATH = CONFIG_DIR / "mapping-fixture.json"
DEFAULT_FROZEN_OUT_PATH = CONFIG_DIR / "model" / "scorecard-v1-frozen.json"

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_VALID_FAMILIES: frozenset[str] = frozenset({"M0", "M1", "M2", "M3"})
_VALID_HORIZONS: frozenset[int] = frozenset({90, 180})

for _sys_dir in (EXP_DIR, ENGINE_DIR, VENDOR_DIR):
    _dir_str = str(_sys_dir)
    if _dir_str not in sys.path:
        sys.path.insert(0, _dir_str)

from harness.run_attempt import (  # noqa: E402
    DEFAULT_FEATURE_IDS,
    HarnessError,
    SURVEY_FEATURE_IDS,
    VALID_NA_STRATEGIES,
    _build_feature_matrix,
    _fit_m3_prior_weights,
    _score_m2_groups,
    build_m2_groups,
    evaluate_attempt_eligibility,
    extract_voluntary_labels,
    load_engine,
    load_verified_preregistration,
    parse_as_of_date,
    resolve_research_weights,
    verify_experiments_log,
)
from harness.stats import (  # noqa: E402
    brier_score,
    delong_auc_ci,
    fit_calibration_slope,
    fit_logistic_newton,
)


class SelectionError(HarnessError):
    """Raised when selection, frozen model verification, or freezing fails."""


def compute_frozen_model_sha256(payload: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 of frozen model payload excluding 'sha256'."""
    canonical_sha256 = load_engine()["canonical"].canonical_sha256
    body = {k: v for k, v in payload.items() if k != "sha256"}
    return canonical_sha256(body)


def _validate_inner_frozen_spec(
    spec: Mapping[str, Any],
    *,
    label: str,
    require_outer_fields: bool,
) -> None:
    req = [
        "version",
        "family",
        "horizon_days",
        "features",
        "na_strategy",
        "calibration_slope",
        "calibration_intercept_fixture",
        "oof_shrinkage",
        "research_attempt",
    ]
    if require_outer_fields:
        req.extend(["survey_variant", "sha256"])
    for key in req:
        if key not in spec:
            raise SelectionError(f"{label} missing required key: {key}")

    if not require_outer_fields:
        if "survey_variant" in spec:
            raise SelectionError(f"{label} must not contain nested survey_variant")
        if "sha256" in spec:
            raise SelectionError(f"{label} must not contain nested sha256")

    if not isinstance(spec["version"], str) or not spec["version"].strip():
        raise SelectionError(f"{label}.version must be a non-empty string")
    if spec["family"] not in _VALID_FAMILIES:
        raise SelectionError(f"{label}.family invalid: {spec['family']!r}")
    if isinstance(spec["horizon_days"], bool) or spec["horizon_days"] not in _VALID_HORIZONS:
        raise SelectionError(f"{label}.horizon_days invalid: {spec['horizon_days']!r}")
    if spec["na_strategy"] not in VALID_NA_STRATEGIES:
        raise SelectionError(f"{label}.na_strategy invalid: {spec['na_strategy']!r}")

    for num_key in ("calibration_slope", "calibration_intercept_fixture", "oof_shrinkage"):
        val = spec[num_key]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
            raise SelectionError(f"{label}.{num_key} must be a finite float")

    feats = spec["features"]
    if not isinstance(feats, dict):
        raise SelectionError(f"{label}.features must be an object")
    for fkey in (
        "ids",
        "directions",
        "weights",
        "research_weights",
        "m2_groups",
        "standardization",
        "m0_config",
    ):
        if fkey not in feats:
            raise SelectionError(f"{label}.features missing key: {fkey}")

    if not isinstance(feats["ids"], list) or not feats["ids"]:
        raise SelectionError(f"{label}.features.ids must be a non-empty list")

    ra = spec["research_attempt"]
    if not isinstance(ra, dict) or not ra.get("attempt_id") or not _SHA256_HEX_RE.match(str(ra.get("line_hash", ""))):
        raise SelectionError(f"{label}.research_attempt must contain attempt_id and 64-hex line_hash")


def verify_frozen_model(path_or_dict: str | Path | Mapping[str, Any]) -> dict[str, Any]:
    """Load (if path) and verify frozen model schema and canonical SHA-256 digest."""
    if isinstance(path_or_dict, (str, Path)):
        p = Path(path_or_dict)
        if not p.is_file():
            raise SelectionError(f"Frozen model file not found: {p}")
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SelectionError(f"Invalid frozen model JSON at {p}: {exc}") from exc
    elif isinstance(path_or_dict, Mapping):
        raw = dict(path_or_dict)
    else:
        raise SelectionError(f"Unsupported frozen model input type: {type(path_or_dict).__name__}")

    if not isinstance(raw, dict):
        raise SelectionError("Frozen model payload must be a JSON object")

    _validate_inner_frozen_spec(raw, label="frozen_model", require_outer_fields=True)

    declared_sha = raw.get("sha256")
    if not isinstance(declared_sha, str) or not _SHA256_HEX_RE.match(declared_sha):
        raise SelectionError(f"Malformed frozen model sha256: {declared_sha!r}")

    computed_sha = compute_frozen_model_sha256(raw)
    if computed_sha != declared_sha:
        raise SelectionError(
            f"Frozen model SHA-256 mismatch: expected {declared_sha}, computed {computed_sha}"
        )

    sv = raw.get("survey_variant")
    if sv is not None:
        if not isinstance(sv, Mapping):
            raise SelectionError("frozen_model.survey_variant must be an object or null")
        _validate_inner_frozen_spec(sv, label="frozen_model.survey_variant", require_outer_fields=False)
        if int(sv["horizon_days"]) != int(raw["horizon_days"]):
            raise SelectionError("frozen_model.survey_variant horizon_days must match default horizon")

    return raw


def _na_tie_rank(na_strategy: str) -> int:
    order = {
        "unscaled": 0,
        "applicable_normalized": 1,
        "neutral_imputation": 2,
        "standardized_neutral": 3,
    }
    return order.get(na_strategy, 99)


def _compute_repeat_win_rate(
    incumbent: Mapping[str, Any],
    challenger: Mapping[str, Any],
) -> float:
    inc_reps = incumbent.get("repeat_metrics")
    chl_reps = challenger.get("repeat_metrics")
    if isinstance(inc_reps, list) and isinstance(chl_reps, list) and inc_reps and chl_reps:
        inc_map = {
            int(r["repeat"]): r
            for r in inc_reps
            if isinstance(r, Mapping) and r.get("auc") is not None and r.get("brier") is not None
        }
        chl_map = {
            int(r["repeat"]): r
            for r in chl_reps
            if isinstance(r, Mapping) and r.get("auc") is not None and r.get("brier") is not None
        }
        common = sorted(set(inc_map.keys()) & set(chl_map.keys()))
        if common:
            wins = sum(
                1
                for k in common
                if float(chl_map[k]["auc"]) > float(inc_map[k]["auc"])
                and float(chl_map[k]["brier"]) < float(inc_map[k]["brier"])
            )
            return wins / len(common)

    d_auc = float(challenger["oof_auc"]) - float(incumbent["oof_auc"])
    d_brier = float(challenger["oof_brier"]) - float(incumbent["oof_brier"])
    return 1.0 if (d_auc > 0.0 and d_brier < 0.0) else 0.0


def _challenger_displaces_incumbent(
    incumbent: Mapping[str, Any],
    challenger: Mapping[str, Any],
    tie_rule: Mapping[str, Any],
) -> tuple[bool, dict[str, float]]:
    delta_auc = float(challenger["oof_auc"]) - float(incumbent["oof_auc"])
    delta_brier = float(challenger["oof_brier"]) - float(incumbent["oof_brier"])
    win_rate = _compute_repeat_win_rate(incumbent, challenger)
    displaces = (
        delta_auc >= float(tie_rule["delta_auc_min"])
        and delta_brier <= float(tie_rule["delta_brier_max"])
        and win_rate >= float(tie_rule["repeat_win_rate_min"])
    )
    return displaces, {
        "delta_auc": delta_auc,
        "delta_brier": delta_brier,
        "repeat_win_rate": win_rate,
    }


def select_horizon_winner(
    entries: Sequence[Mapping[str, Any]],
    prereg: Mapping[str, Any],
    horizon_days: int,
) -> dict[str, Any]:
    """Evaluate eligibility and apply M1 > M0 > M2 > M3 tie rule within one horizon."""
    tie_rule = prereg["tie_rule"]
    priority = [str(f) for f in tie_rule["priority"]]

    candidates = [
        e
        for e in entries
        if int(e.get("horizon_days", -1)) == int(horizon_days)
        and str(e.get("survey_scope", "aggregate_only")) == "aggregate_only"
    ]

    assessments: list[dict[str, Any]] = []
    eligible_by_family: dict[str, list[dict[str, Any]]] = {}

    for entry in candidates:
        elig, reasons = evaluate_attempt_eligibility(
            entry,
            prereg,
            horizon_days=horizon_days,
            model_family=str(entry["model_family"]),
        )
        rec = dict(entry)
        rec["eligible"] = elig
        rec["eligibility_reasons"] = reasons
        assessments.append(
            {
                "attempt_id": entry["attempt_id"],
                "model_family": entry["model_family"],
                "na_strategy": entry["na_strategy"],
                "oof_auc": entry.get("oof_auc"),
                "oof_auc_ci95": entry.get("oof_auc_ci95"),
                "oof_brier": entry.get("oof_brier"),
                "sign_stability_min_pct": entry.get("sign_stability_min_pct"),
                "df_eff_mean": entry.get("df_eff_mean"),
                "eligible": elig,
                "eligibility_reasons": reasons,
            }
        )
        if elig:
            eligible_by_family.setdefault(str(entry["model_family"]), []).append(rec)

    if not eligible_by_family:
        return {
            "horizon_days": int(horizon_days),
            "eligible": False,
            "winner": None,
            "candidates": assessments,
            "comparisons": [],
        }

    # Best eligible NA strategy within each model family
    best_by_family: dict[str, dict[str, Any]] = {}
    for fam, fam_entries in eligible_by_family.items():
        best_by_family[fam] = max(
            fam_entries,
            key=lambda e: (
                float(e["oof_auc"]),
                -float(e["oof_brier"]),
                -_na_tie_rank(str(e["na_strategy"])),
            ),
        )

    ordered_fams = [fam for fam in priority if fam in best_by_family]
    incumbent = best_by_family[ordered_fams[0]]
    comparisons: list[dict[str, Any]] = []

    for fam in ordered_fams[1:]:
        challenger = best_by_family[fam]
        displaces, stats_cmp = _challenger_displaces_incumbent(incumbent, challenger, tie_rule)
        comparisons.append(
            {
                "incumbent_id": incumbent["attempt_id"],
                "incumbent_family": incumbent["model_family"],
                "challenger_id": challenger["attempt_id"],
                "challenger_family": challenger["model_family"],
                "displaced": displaces,
                **stats_cmp,
            }
        )
        if displaces:
            incumbent = challenger

    return {
        "horizon_days": int(horizon_days),
        "eligible": True,
        "winner": incumbent,
        "candidates": assessments,
        "comparisons": comparisons,
    }


def evaluate_nested_selection(
    entries: Sequence[Mapping[str, Any]],
    prereg: Mapping[str, Any],
    horizon_days: int,
) -> dict[str, Any]:
    """Apply eligibility + tie rule inside EVERY outer fold using stored inner-CV results (FR-17)."""
    candidates = [
        e
        for e in entries
        if int(e.get("horizon_days", -1)) == int(horizon_days)
        and str(e.get("survey_scope", "aggregate_only")) == "aggregate_only"
        and isinstance(e.get("outer_folds"), list)
        and len(e["outer_folds"]) > 0
    ]
    if not candidates:
        return {
            "horizon_days": int(horizon_days),
            "outer_folds_available": False,
            "total_outer_folds": 0,
            "eligible_outer_fold_pct": None,
            "selection_counts_by_attempt": {},
            "nested_oof_auc": None,
            "nested_oof_auc_se": None,
            "nested_oof_auc_ci95": None,
            "nested_oof_brier": None,
        }

    n_folds = len(candidates[0]["outer_folds"])
    if any(len(c["outer_folds"]) != n_folds for c in candidates):
        raise SelectionError("Outer-fold counts differ across logged attempts")

    rep_preds: dict[int, dict[int, float]] = {}
    rep_ys: dict[int, dict[int, int]] = {}
    selection_counts: dict[str, int] = {}
    eligible_folds = 0

    for f_idx in range(n_folds):
        fold_candidates: list[dict[str, Any]] = []
        fold_by_id: dict[str, Mapping[str, Any]] = {}

        ref_fold = candidates[0]["outer_folds"][f_idx]
        rep_id = int(ref_fold["repeat"])
        val_indices = [int(i) for i in ref_fold["val_indices"]]
        val_y = [int(v) for v in ref_fold["val_y"]]

        for cand in candidates:
            f_rec = cand["outer_folds"][f_idx]
            if [int(i) for i in f_rec["val_indices"]] != val_indices:
                raise SelectionError(
                    f"Outer-fold val_indices mismatch for {cand['attempt_id']} at fold {f_idx}"
                )
            inner = f_rec["inner_summary"]
            aucs = inner.get("inner_fold_aucs") or []
            briers = inner.get("inner_fold_briers") or []
            in_reps = [
                {"repeat": i, "auc": auc_v, "brier": bs_v}
                for i, (auc_v, bs_v) in enumerate(zip(aucs, briers))
                if auc_v is not None and bs_v is not None
            ]
            virt = {
                "attempt_id": cand["attempt_id"],
                "horizon_days": int(horizon_days),
                "survey_scope": "aggregate_only",
                "model_family": cand["model_family"],
                "na_strategy": cand["na_strategy"],
                "oof_auc": inner["inner_auc"],
                "oof_auc_ci95": inner["inner_auc_ci95"],
                "oof_brier": inner["inner_brier"],
                "sign_stability_min_pct": inner["inner_sign_stability_min_pct"],
                "df_eff_mean": inner["inner_df_eff_mean"],
                "m0_max_feature_energy_share": inner.get("inner_m0_max_feature_energy_share"),
                "m0_active_fold_pct": inner.get("inner_m0_active_fold_pct"),
                "repeat_metrics": in_reps,
            }
            fold_candidates.append(virt)
            fold_by_id[str(cand["attempt_id"])] = f_rec

        inner_sel = select_horizon_winner(fold_candidates, prereg, horizon_days)
        if inner_sel["eligible"] and inner_sel["winner"] is not None:
            eligible_folds += 1
            chosen_id = str(inner_sel["winner"]["attempt_id"])
            selection_counts[chosen_id] = selection_counts.get(chosen_id, 0) + 1
            chosen_probs = [float(p) for p in fold_by_id[chosen_id]["val_probs"]]
        else:
            selection_counts["__none_eligible__"] = (
                selection_counts.get("__none_eligible__", 0) + 1
            )
            base_rate = float(ref_fold["inner_summary"].get("inner_train_pos_rate", 0.5))
            chosen_probs = [base_rate] * len(val_indices)

        r_p = rep_preds.setdefault(rep_id, {})
        r_y = rep_ys.setdefault(rep_id, {})
        for idx_pos, p_v, y_v in zip(val_indices, chosen_probs, val_y):
            r_p[idx_pos] = p_v
            r_y[idx_pos] = y_v

    rep_aucs: list[float] = []
    rep_ses: list[float] = []
    rep_briers: list[float] = []
    for rep_id in sorted(rep_preds.keys()):
        keys = sorted(rep_preds[rep_id].keys())
        p_vec = [rep_preds[rep_id][k] for k in keys]
        y_vec = [rep_ys[rep_id][k] for k in keys]
        dl = delong_auc_ci(y_vec, p_vec)
        rep_aucs.append(float(dl["auc"]))
        rep_ses.append(float(dl["se"]))
        rep_briers.append(float(brier_score(y_vec, p_vec)))

    nested_auc = sum(rep_aucs) / len(rep_aucs)
    nested_se = float(statistics.median(rep_ses))
    z_crit = statistics.NormalDist().inv_cdf(0.975)
    nested_ci = [
        max(0.0, nested_auc - z_crit * nested_se),
        min(1.0, nested_auc + z_crit * nested_se),
    ]
    nested_brier = sum(rep_briers) / len(rep_briers)

    return {
        "horizon_days": int(horizon_days),
        "outer_folds_available": True,
        "total_outer_folds": n_folds,
        "eligible_outer_fold_pct": (eligible_folds / n_folds) * 100.0,
        "selection_counts_by_attempt": dict(sorted(selection_counts.items())),
        "nested_oof_auc": nested_auc,
        "nested_oof_auc_se": nested_se,
        "nested_oof_auc_ci95": nested_ci,
        "nested_oof_brier": nested_brier,
    }


def _strip_heavy_entry_fields(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in entry.items()
        if k not in ("outer_folds", "repeat_metrics", "naive_baselines", "quality_report")
    }


def select_from_entries(
    entries: Sequence[Mapping[str, Any]],
    prereg: Mapping[str, Any],
) -> dict[str, Any]:
    """Select default winner via D29 horizon rule + tie rule without touching experiments.jsonl."""
    horizon_order = [int(h) for h in prereg["horizon_rule"]["order"]]
    horizon_results: dict[str, Any] = {}

    for h in horizon_order:
        horizon_results[str(h)] = select_horizon_winner(entries, prereg, h)

    frozen_horizon: int | None = None
    winner_raw: dict[str, Any] | None = None
    for h in horizon_order:
        h_res = horizon_results[str(h)]
        if h_res["eligible"] and h_res["winner"] is not None:
            frozen_horizon = h
            winner_raw = h_res["winner"]
            break

    if frozen_horizon is None or winner_raw is None:
        return {
            "status": "failed",
            "fallback_mode": True,
            "frozen_horizon": None,
            "winner": None,
            "survey_variant_attempt": None,
            "nested_cv": None,
            "horizon_evaluations": {
                k: {
                    "eligible": v["eligible"],
                    "winner_id": v["winner"]["attempt_id"] if v["winner"] else None,
                    "candidates": v["candidates"],
                    "comparisons": v["comparisons"],
                }
                for k, v in horizon_results.items()
            },
        }

    nested_cv = evaluate_nested_selection(entries, prereg, frozen_horizon)

    # Optional D18 identified survey variant (EXP-12) at the frozen horizon
    survey_entries = [
        e
        for e in entries
        if str(e.get("survey_scope")) == "identified_opt_in"
        and int(e.get("horizon_days", -1)) == frozen_horizon
    ]
    survey_variant_attempt: dict[str, Any] | None = None
    if survey_entries:
        sv_raw = survey_entries[-1]
        sv_elig, sv_reasons = evaluate_attempt_eligibility(
            sv_raw,
            prereg,
            horizon_days=frozen_horizon,
            model_family=str(sv_raw["model_family"]),
        )
        sv_copy = _strip_heavy_entry_fields(sv_raw)
        sv_copy["eligible"] = sv_elig
        sv_copy["eligibility_reasons"] = sv_reasons
        if sv_elig:
            survey_variant_attempt = sv_copy

    return {
        "status": "selected",
        "fallback_mode": False,
        "frozen_horizon": frozen_horizon,
        "winner": _strip_heavy_entry_fields(winner_raw),
        "survey_variant_attempt": survey_variant_attempt,
        "nested_cv": nested_cv,
        "horizon_evaluations": {
            k: {
                "eligible": v["eligible"],
                "winner_id": v["winner"]["attempt_id"] if v["winner"] else None,
                "candidates": v["candidates"],
                "comparisons": v["comparisons"],
            }
            for k, v in horizon_results.items()
        },
    }


def select_from_log(
    *,
    prereg_path: str | Path = DEFAULT_PREREG_PATH,
    hashes_path: str | Path = DEFAULT_HASHES_PATH,
    log_path: str | Path = DEFAULT_LOG_PATH,
) -> dict[str, Any]:
    """Verify preregistration lock & experiments.jsonl hash chain and select winning model."""
    prereg, _ = load_verified_preregistration(prereg_path, hashes_path)
    entries = verify_experiments_log(log_path)
    return select_from_entries(entries, prereg)


def _fit_full_cohort_spec(
    attempt_entry: Mapping[str, Any],
    *,
    active_tables: Mapping[str, list[dict[str, Any]]],
    active_eids: Sequence[str],
    y_full: Sequence[int],
    as_of_date: datetime.date,
    survey_identified: bool,
    prereg: Mapping[str, Any],
    features_mod: Any,
    model_mod: Any,
) -> dict[str, Any]:
    family = str(attempt_entry["model_family"])
    na_strategy = str(attempt_entry["na_strategy"])
    horizon_days = int(attempt_entry["horizon_days"])
    feature_ids = (
        list(DEFAULT_FEATURE_IDS) + list(SURVEY_FEATURE_IDS)
        if survey_identified
        else list(DEFAULT_FEATURE_IDS)
    )
    rw = resolve_research_weights(prereg["research_weights"], feature_ids)
    directions = {fid: 1 for fid in feature_ids}

    feat_res = features_mod.compute_features(
        active_tables,
        as_of_date,
        survey_identified=survey_identified,
        fitted_params=None,
    )
    rows_full = [feat_res.rows[eid] for eid in active_eids]
    means, stds = model_mod.compute_feature_stats(rows_full, feature_ids)

    m2_groups_out: dict[str, list[str]] | None = None
    m0_config_out: dict[str, Any] | None = None
    standardization_out: dict[str, dict[str, float]] | None = None

    if family == "M1":
        scores_full = model_mod.score_linear_model(
            rows_full,
            dict(rw),
            na_strategy=na_strategy,
            max_weights=dict(rw),
            feature_means=means,
            feature_stds=stds,
        )
        cal = fit_calibration_slope(scores_full, y_full)
        b_full = float(cal["slope"])
        a_full = float(cal["intercept"])
        weights_out: dict[str, float] = dict(rw)
        if na_strategy in ("neutral_imputation", "standardized_neutral"):
            standardization_out = {"means": dict(means), "stds": dict(stds)}

    elif family == "M0":
        m0_cfg = dict(prereg.get("m0_config") or {})
        tol = float(m0_cfg.get("power_iter_tol", model_mod.M0_DEFAULT_TOL))
        max_iter = int(m0_cfg.get("power_iter_max_steps", model_mod.M0_DEFAULT_MAX_ITER))
        min_pos = int(m0_cfg.get("min_positive_loadings", model_mod.M0_MIN_POSITIVE_LOADINGS))
        m0_state = model_mod.fit_m0_weights(
            rows_full,
            list(feature_ids),
            dict(rw),
            max_iter=max_iter,
            tol=tol,
            min_positive=min_pos,
        )
        scores_full = model_mod.score_m0(rows_full, m0_state)
        cal = fit_calibration_slope(scores_full, y_full)
        b_full = float(cal["slope"])
        a_full = float(cal["intercept"])
        weights_out = {k: float(v) for k, v in m0_state["weights"].items()}
        standardization_out = {
            "means": {k: float(v) for k, v in m0_state["feature_means"].items()},
            "stds": {k: float(v) for k, v in m0_state["feature_stds"].items()},
        }
        m0_config_out = {
            "tol": tol,
            "max_iter": max_iter,
            "min_positive": min_pos,
            "power_iter_tol": tol,
            "power_iter_max_steps": max_iter,
            "min_positive_loadings": min_pos,
        }

    elif family == "M2":
        m2_groups = build_m2_groups(prereg, feature_ids)
        x_full = _score_m2_groups(rows_full, m2_groups, rw, na_strategy, means, stds, model_mod)
        fit = fit_logistic_newton(
            x_full, y_full, ridge_lambda=0.0, fit_intercept=True, non_negative=True
        )
        alpha_1 = float(fit["weights"][0])
        alpha_2 = float(fit["weights"][1])
        scores_full = [alpha_1 * r[0] + alpha_2 * r[1] for r in x_full]
        b_full = 1.0
        a_full = float(fit["intercept"])
        weights_out = {"pay_career": alpha_1, "behaviour_context": alpha_2}
        m2_groups_out = m2_groups
        if na_strategy in ("neutral_imputation", "standardized_neutral"):
            standardization_out = {"means": dict(means), "stds": dict(stds)}

    elif family == "M3":
        lam_raw = attempt_entry.get("lambda_median")
        if lam_raw is None:
            lam_list = attempt_entry.get("selected_lambdas")
            lam_raw = statistics.median(lam_list) if lam_list else 8.0
        lam_final = float(lam_raw)
        x_full = _build_feature_matrix(rows_full, feature_ids, na_strategy, means, stds)
        w_prior = _fit_m3_prior_weights(
            rows_full, y_full, feature_ids, rw, na_strategy, means, stds, model_mod
        )
        fit = fit_logistic_newton(
            x_full,
            y_full,
            ridge_lambda=lam_final,
            prior_weights=w_prior,
            fit_intercept=True,
            non_negative=False,
        )
        w_fit = [float(v) for v in fit["weights"]]
        scores_full = [sum(xi * wi for xi, wi in zip(row, w_fit)) for row in x_full]
        b_full = 1.0
        a_full = float(fit["intercept"])
        weights_out = dict(zip(feature_ids, w_fit))
        standardization_out = {"means": dict(means), "stds": dict(stds)}

    else:
        raise SelectionError(f"Unsupported model family for freezing: {family!r}")

    s_oof_raw = attempt_entry.get("oof_cal_slope")
    s_oof = float(s_oof_raw) if s_oof_raw is not None else 1.0
    oof_shrinkage = max(0.0, min(1.0, s_oof))
    calibration_slope = oof_shrinkage * b_full

    mean_y = sum(y_full) / len(y_full)
    if 0.0 < mean_y < 1.0:
        linear_terms = [calibration_slope * s for s in scores_full]
        calibration_intercept_fixture = float(
            model_mod.solve_bisection_intercept(linear_terms, mean_y, tol=1e-9)
        )
    else:
        calibration_intercept_fixture = a_full

    features_payload: dict[str, Any] = {
        "ids": feature_ids,
        "directions": directions,
        "weights": weights_out,
        "research_weights": rw,
        "m2_groups": m2_groups_out,
        "standardization": standardization_out,
        "m0_config": m0_config_out,
    }
    if na_strategy == "applicable_normalized":
        features_payload["max_weights"] = dict(rw)

    return {
        "version": "scorecard-v1",
        "family": family,
        "horizon_days": horizon_days,
        "features": features_payload,
        "na_strategy": na_strategy,
        "calibration_slope": float(calibration_slope),
        "calibration_intercept_fixture": float(calibration_intercept_fixture),
        "oof_shrinkage": float(oof_shrinkage),
        "research_attempt": {
            "attempt_id": str(attempt_entry["attempt_id"]),
            "line_hash": str(attempt_entry["line_hash"]),
        },
    }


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


def freeze_selected_model(
    selection: Mapping[str, Any],
    *,
    input_path: str | Path,
    freeze_out: str | Path,
    prereg: Mapping[str, Any],
    as_of: str | datetime.date | None = None,
    aliases_path: str | Path = DEFAULT_ALIASES_PATH,
    fixture_mapping_path: str | Path = DEFAULT_FIXTURE_MAPPING_PATH,
    exclude_ids_path: str | Path | None = None,
) -> dict[str, Any]:
    """Refit winning model (and optional EXP-12 survey_variant) once on full active cohort and write frozen JSON."""
    if selection.get("status") != "selected" or selection.get("winner") is None:
        raise SelectionError("Cannot freeze model: no eligible winner selected (research failed)")

    winner = selection["winner"]
    horizon_days = int(selection["frozen_horizon"])
    as_of_date = parse_as_of_date(as_of if as_of is not None else prereg["as_of_date"])

    engine = load_engine()
    xlsx_mod = engine["xlsx"]
    mapping_mod = engine["mapping"]
    load_mod = engine["load"]
    cut_mod = engine["cut"]
    quality_mod = engine["quality"]
    features_mod = engine["features"]
    model_mod = engine["model"]

    wb_path = Path(input_path)
    inspect_report = xlsx_mod.inspect_workbook(wb_path)
    mapping_res = mapping_mod.resolve_mapping(
        inspect_report,
        aliases_path=Path(aliases_path),
        fixture_mapping_path=Path(fixture_mapping_path),
    )
    wb_data = xlsx_mod.read_workbook(wb_path)
    exclude_ids = (
        load_mod.read_exclude_ids_file(exclude_ids_path) if exclude_ids_path is not None else None
    )

    def _prepare_cohort(*, survey_identified: bool) -> tuple[dict[str, list[dict[str, Any]]], list[str], list[int]]:
        loaded = load_mod.load_tables(
            wb_data,
            mapping_res,
            exclude_ids=exclude_ids,
            include_labels=True,
            survey_identified=survey_identified,
        )
        cut_res = cut_mod.apply_as_of_cut(loaded, as_of_date)
        quality_res = quality_mod.run_quality_audit(
            cut_res,
            loaded_raw_tables=loaded.tables,
            include_labels_check=True,
            labels=loaded.labels,
        )
        eids = list(quality_res.active_employee_ids)
        lbl_info = extract_voluntary_labels(eids, loaded.labels, horizon_days, as_of=as_of_date)
        return quality_res.active_tables, eids, lbl_info["y"]

    def_tables, def_eids, def_y = _prepare_cohort(survey_identified=False)
    frozen_payload = _fit_full_cohort_spec(
        winner,
        active_tables=def_tables,
        active_eids=def_eids,
        y_full=def_y,
        as_of_date=as_of_date,
        survey_identified=False,
        prereg=prereg,
        features_mod=features_mod,
        model_mod=model_mod,
    )

    sv_attempt = selection.get("survey_variant_attempt")
    if sv_attempt is not None:
        sv_tables, sv_eids, sv_y = _prepare_cohort(survey_identified=True)
        frozen_payload["survey_variant"] = _fit_full_cohort_spec(
            sv_attempt,
            active_tables=sv_tables,
            active_eids=sv_eids,
            y_full=sv_y,
            as_of_date=as_of_date,
            survey_identified=True,
            prereg=prereg,
            features_mod=features_mod,
            model_mod=model_mod,
        )
    else:
        frozen_payload["survey_variant"] = None

    frozen_payload["sha256"] = compute_frozen_model_sha256(frozen_payload)
    verify_frozen_model(frozen_payload)
    _atomic_write_json(Path(freeze_out), frozen_payload)
    return frozen_payload


def select_and_freeze(
    *,
    input_path: str | Path,
    freeze_out: str | Path = DEFAULT_FROZEN_OUT_PATH,
    prereg_path: str | Path = DEFAULT_PREREG_PATH,
    hashes_path: str | Path = DEFAULT_HASHES_PATH,
    log_path: str | Path = DEFAULT_LOG_PATH,
    as_of: str | datetime.date | None = None,
    aliases_path: str | Path = DEFAULT_ALIASES_PATH,
    fixture_mapping_path: str | Path = DEFAULT_FIXTURE_MAPPING_PATH,
    exclude_ids_path: str | Path | None = None,
) -> dict[str, Any]:
    """Run lock/log verification, select winning model via D29/tie rule, and freeze JSON."""
    prereg, _ = load_verified_preregistration(prereg_path, hashes_path)
    entries = verify_experiments_log(log_path)
    selection = select_from_entries(entries, prereg)
    frozen = freeze_selected_model(
        selection,
        input_path=input_path,
        freeze_out=freeze_out,
        prereg=prereg,
        as_of=as_of,
        aliases_path=aliases_path,
        fixture_mapping_path=fixture_mapping_path,
        exclude_ids_path=exclude_ids_path,
    )
    return {
        "selection": selection,
        "frozen_model": frozen,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="select.py",
        description="Select winning D13 model via nested CV + D29 horizon rule and optionally freeze",
    )
    parser.add_argument("--prereg", default=str(DEFAULT_PREREG_PATH), help="Path to preregistration.json")
    parser.add_argument("--hashes", default=str(DEFAULT_HASHES_PATH), help="Path to holdout-hashes.json")
    parser.add_argument("--log", default=str(DEFAULT_LOG_PATH), help="Path to experiments.jsonl")
    parser.add_argument("--freeze-out", default=None, help="Optional output path for frozen model JSON")
    parser.add_argument("--input", default=None, help="Labeled .xlsx workbook (required with --freeze-out)")
    parser.add_argument("--as-of", default=None, help="ISO as-of date (default from preregistration)")
    parser.add_argument("--aliases", default=str(DEFAULT_ALIASES_PATH), help="Path to aliases.json")
    parser.add_argument(
        "--fixture-mapping",
        default=str(DEFAULT_FIXTURE_MAPPING_PATH),
        help="Path to mapping-fixture.json",
    )
    parser.add_argument("--exclude-ids", default=None, help="Optional exclude-ids file")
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
        prereg, _ = load_verified_preregistration(args.prereg, args.hashes)
        entries = verify_experiments_log(args.log)
        selection = select_from_entries(entries, prereg)

        out_payload: dict[str, Any] = dict(selection)
        if args.freeze_out is not None:
            if not args.input:
                raise SelectionError("--input is required when --freeze-out is specified")
            frozen = freeze_selected_model(
                selection,
                input_path=args.input,
                freeze_out=args.freeze_out,
                prereg=prereg,
                as_of=args.as_of,
                aliases_path=args.aliases,
                fixture_mapping_path=args.fixture_mapping,
                exclude_ids_path=args.exclude_ids,
            )
            out_payload["freeze_out"] = str(args.freeze_out)
            out_payload["frozen_sha256"] = frozen["sha256"]
    except Exception as exc:
        sys.stdout.write(
            json.dumps(
                {
                    "status": "error",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        return 2 if isinstance(exc, HarnessError) else 1

    sys.stdout.write(json.dumps(out_payload, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
