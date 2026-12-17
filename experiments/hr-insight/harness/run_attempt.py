#!/usr/bin/env python3
"""Pre-registered research attempt runner for HR Insight (Step 6b — FR-14..FR-22, FR-41)."""

from __future__ import annotations

import sys

MIN_PYTHON = (3, 11)


def check_python_version(version_info: tuple[int, ...] | None = None) -> int:
    """Verify Python >= 3.11; print install guidance to stderr and return 3 if older."""
    ver = sys.version_info if version_info is None else version_info
    if tuple(ver[:2]) < MIN_PYTHON:
        found = ".".join(str(x) for x in ver[:3])
        sys.stderr.write(
            f"Error: HR Insight research harness requires Python 3.11+ (found {found}).\n"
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
import statistics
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

DEFAULT_FEATURE_IDS: tuple[str, ...] = (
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
SURVEY_FEATURE_IDS: tuple[str, ...] = ("S8a", "S8b", "S8c")
VALID_NA_STRATEGIES: frozenset[str] = frozenset(
    {"unscaled", "applicable_normalized", "neutral_imputation", "standardized_neutral"}
)

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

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
_EMPLOYEE_OWNED_TABLES: frozenset[str] = frozenset(
    {
        "employees_current",
        "employees_master",
        "compensation",
        "promotion_reviews",
        "performance_reviews",
        "attendance_monthly",
        "leave_requests",
        "training_enrollments",
        "oncall_shifts",
        "survey_responses",
    }
)

for _sys_dir in (EXP_DIR, ENGINE_DIR, VENDOR_DIR):
    _dir_str = str(_sys_dir)
    if _dir_str not in sys.path:
        sys.path.insert(0, _dir_str)

from harness.stats import (  # noqa: E402
    brier_score,
    brier_skill_score,
    check_band_ordering,
    delong_auc_ci,
    fit_calibration_slope,
    fit_logistic_newton,
    naive_single_feature_baselines,
    predict_logistic_proba,
    stratified_kfold_splits,
    verify_preregistration_lock,
)


class HarnessError(ValueError):
    """Base error for research harness validation and execution failures."""


class LockVerificationError(HarnessError):
    """Raised when preregistration.json or holdout-hashes.json fails lock verification."""


class LogIntegrityError(HarnessError):
    """Raised when experiments.jsonl hash chain or formatting fails verification."""


class AttemptRefusedError(HarnessError):
    """Raised when an attempt violates FR-18 cap, duplicates, or prerequisites."""


def load_engine() -> dict[str, Any]:
    """Import engine modules dynamically so AST stdlib-only scans remain compliant."""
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


def parse_as_of_date(as_of: str | datetime.date) -> datetime.date:
    """Parse an ISO date or return datetime.date."""
    if isinstance(as_of, datetime.datetime):
        return as_of.date()
    if isinstance(as_of, datetime.date):
        return as_of
    if isinstance(as_of, str):
        try:
            return datetime.date.fromisoformat(as_of.strip())
        except ValueError as exc:
            raise HarnessError(f"Invalid ISO as_of date {as_of!r}: {exc}") from exc
    raise HarnessError(f"Unsupported as_of type: {type(as_of).__name__}")


def load_verified_preregistration(
    prereg_path: str | Path,
    hashes_path: str | Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify preregistration lock before touching any workbook and return (prereg, lock_res)."""
    lock = verify_preregistration_lock(prereg_path, hashes_path)
    if not lock.get("valid"):
        errs = "; ".join(lock.get("errors") or ["Lock verification failed"])
        raise LockVerificationError(f"Pre-registration lock verification failed: {errs}")
    prereg = json.loads(Path(prereg_path).read_text(encoding="utf-8"))
    return prereg, lock


def verify_experiments_log(log_path: str | Path) -> list[dict[str, Any]]:
    """Verify append-only hash-chained experiments.jsonl integrity and return parsed entries."""
    path = Path(log_path)
    if not path.exists():
        return []
    raw_text = path.read_text(encoding="utf-8")
    if not raw_text:
        return []

    raw_lines = raw_text.splitlines()
    canonical_sha256 = load_engine()["canonical"].canonical_sha256

    entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    expected_prev = "GENESIS"

    for idx, line in enumerate(raw_lines):
        if not line.strip():
            raise LogIntegrityError(f"Blank line detected at {path}:{idx + 1}")
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LogIntegrityError(f"Invalid JSON at {path}:{idx + 1}: {exc}") from exc

        if not isinstance(obj, dict):
            raise LogIntegrityError(f"Log line {idx + 1} is not a JSON object")

        attempt_id = obj.get("attempt_id")
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            raise LogIntegrityError(f"Log line {idx + 1} missing valid attempt_id")
        if attempt_id in seen_ids:
            raise LogIntegrityError(f"Duplicate attempt_id {attempt_id!r} in {path}")
        seen_ids.add(attempt_id)

        prev_hash = obj.get("prev_hash")
        if prev_hash != expected_prev:
            raise LogIntegrityError(
                f"Hash chain broken at line {idx + 1} ({attempt_id}): "
                f"expected prev_hash={expected_prev!r}, got {prev_hash!r}"
            )

        line_hash = obj.get("line_hash")
        if not isinstance(line_hash, str) or not _SHA256_HEX_RE.match(line_hash):
            raise LogIntegrityError(f"Malformed line_hash at line {idx + 1} ({attempt_id})")

        payload_without_hash = {k: v for k, v in obj.items() if k != "line_hash"}
        computed_hash = canonical_sha256(payload_without_hash)
        if computed_hash != line_hash:
            raise LogIntegrityError(
                f"line_hash mismatch at line {idx + 1} ({attempt_id}): "
                f"stored {line_hash}, computed {computed_hash}"
            )

        entries.append(obj)
        expected_prev = line_hash

    return entries


def _normalize_left_type(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"[\s_\-]+", "", str(val).strip().lower())


def _coerce_flag(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, (int, float)):
        return 1 if int(val) == 1 else 0
    text = str(val).strip().lower()
    if text in ("1", "true", "yes", "y"):
        return 1
    if text in ("0", "false", "no", "n"):
        return 0
    return None


def extract_voluntary_labels(
    active_employee_ids: Sequence[str],
    labels: list[dict[str, Any]] | None,
    horizon_days: int,
    *,
    as_of: datetime.date | None = None,
) -> dict[str, Any]:
    """Extract binary voluntary-exit labels (1 iff exit in horizon AND voluntary left_type)."""
    if not labels:
        raise HarnessError("Workbook has no exit_labels ('퇴사라벨') rows")
    if horizon_days not in (90, 180):
        raise HarnessError(f"Unsupported horizon_days: {horizon_days!r}")

    by_id: dict[str, dict[str, Any]] = {}
    for row in labels:
        eid = str(row.get("employee_id") or "").strip()
        if not eid:
            continue
        if eid in by_id:
            raise HarnessError(f"Duplicate employee_id in exit_labels: {eid!r}")
        by_id[eid] = row

    horizon_col = "left_any_90d" if horizon_days == 90 else "left_any_180d"
    y: list[int] = []
    n_voluntary = 0
    n_involuntary = 0
    n_contract_end = 0
    n_other = 0

    for eid in active_employee_ids:
        lbl = by_id.get(eid)
        if lbl is None:
            raise HarnessError(f"Missing exit_labels row for active employee {eid!r}")

        left_flag = _coerce_flag(lbl.get("left"))
        h_flag = _coerce_flag(lbl.get(horizon_col))
        if h_flag is None and as_of is not None:
            ldate = lbl.get("left_date")
            if isinstance(ldate, datetime.date):
                delta = (ldate - as_of).days
                h_flag = 1 if (0 < delta <= horizon_days) else 0
            else:
                h_flag = 0

        # Do NOT gate on `left == 1`: in the fixture schema `left` denotes
        # 90d voluntary exits only, whereas `left_any_90d`/`left_any_180d`
        # indicate any exit within that horizon.
        left_active = (h_flag == 1) if h_flag is not None else (left_flag == 1)
        if not left_active:
            y.append(0)
            continue

        norm_type = _normalize_left_type(lbl.get("left_type"))
        if norm_type in _INVOLUNTARY_LEFT_TYPES or any(
            m in norm_type
            for m in ("비자발", "해고", "징계", "권고", "정년", "involuntary", "fired", "layoff", "dismiss")
        ):
            n_involuntary += 1
            y.append(0)
        elif norm_type in _CONTRACT_END_LEFT_TYPES or any(
            m in norm_type for m in ("계약만료", "기간만료", "contractend", "contractexpiry")
        ):
            n_contract_end += 1
            y.append(0)
        elif norm_type in _VOLUNTARY_LEFT_TYPES or ("자발" in norm_type and "비자발" not in norm_type):
            n_voluntary += 1
            y.append(1)
        else:
            n_other += 1
            y.append(0)

    return {
        "y": y,
        "n_voluntary": n_voluntary,
        "n_involuntary_in_horizon": n_involuntary,
        "n_contract_end_in_horizon": n_contract_end,
        "n_other_in_horizon": n_other,
    }


def resolve_research_weights(
    raw_weights: Mapping[str, Any],
    feature_ids: Sequence[str],
) -> dict[str, float]:
    """Resolve preregistration research_weights (mapping S4_base + S4_sa_bonus onto S4)."""
    out: dict[str, float] = {}
    for fid in feature_ids:
        if fid in raw_weights:
            out[fid] = float(raw_weights[fid])
        elif fid == "S4" and ("S4_base" in raw_weights or "S4_sa_bonus" in raw_weights):
            out[fid] = float(raw_weights.get("S4_base", 0.0)) + float(
                raw_weights.get("S4_sa_bonus", 0.0)
            )
        else:
            out[fid] = 0.0
    return out


def build_m2_groups(
    prereg: Mapping[str, Any],
    feature_ids: Sequence[str],
) -> dict[str, list[str]]:
    """Build M2 2-group signal partition (attaching survey signals to behaviour_context if active)."""
    raw_groups = prereg.get("m2_groups") or {}
    fset = set(feature_ids)
    pay_career = [str(f) for f in raw_groups.get("pay_career", ()) if str(f) in fset]
    beh_ctx = [str(f) for f in raw_groups.get("behaviour_context", ()) if str(f) in fset]
    for sfid in SURVEY_FEATURE_IDS:
        if sfid in fset and sfid not in beh_ctx and sfid not in pay_career:
            beh_ctx.append(sfid)
    return {
        "pay_career": pay_career,
        "behaviour_context": beh_ctx,
    }


def _index_active_tables(active_tables: Mapping[str, list[dict[str, Any]]]) -> dict[str, Any]:
    by_table_emp: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for tname in _EMPLOYEE_OWNED_TABLES:
        emp_map: dict[str, list[dict[str, Any]]] = {}
        for row in active_tables.get(tname, []):
            eid = str(row.get("employee_id") or "").strip()
            if eid:
                emp_map.setdefault(eid, []).append(row)
        by_table_emp[tname] = emp_map

    resp_to_emp = {
        str(r.get("response_id")): str(r.get("employee_id") or "").strip()
        for r in active_tables.get("survey_responses", [])
        if r.get("response_id") is not None and r.get("employee_id") is not None
    }
    ans_by_emp: dict[str, list[dict[str, Any]]] = {}
    for row in active_tables.get("survey_answers", []):
        eid = str(row.get("employee_id") or "").strip()
        if not eid and row.get("response_id") is not None:
            eid = resp_to_emp.get(str(row.get("response_id")), "")
        if eid:
            ans_by_emp.setdefault(eid, []).append(row)

    return {
        "by_table_emp": by_table_emp,
        "ans_by_emp": ans_by_emp,
        "static_tables": {
            t: list(active_tables[t])
            for t in ("surveys", "survey_questions", "personnel_actions")
            if t in active_tables
        },
    }


def _subset_tables(
    active_tables: Mapping[str, list[dict[str, Any]]],
    subset_ids: Sequence[str],
    indexed: Mapping[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    sub: dict[str, list[dict[str, Any]]] = {}
    by_table_emp = indexed["by_table_emp"]
    for tname in active_tables:
        if tname in _EMPLOYEE_OWNED_TABLES:
            emp_map = by_table_emp[tname]
            rows: list[dict[str, Any]] = []
            for eid in subset_ids:
                if eid in emp_map:
                    rows.extend(emp_map[eid])
            sub[tname] = rows
        elif tname == "survey_answers":
            ans_map = indexed["ans_by_emp"]
            rows = []
            for eid in subset_ids:
                if eid in ans_map:
                    rows.extend(ans_map[eid])
            sub[tname] = rows
        elif tname in indexed["static_tables"]:
            sub[tname] = indexed["static_tables"][tname]
    return sub


def _sigmoid(eta: float) -> float:
    if eta >= 0.0:
        return 1.0 / (1.0 + math.exp(-eta))
    e = math.exp(eta)
    return e / (1.0 + e)


def _build_feature_matrix(
    rows: Sequence[Mapping[str, float | None]],
    feature_ids: Sequence[str],
    na_strategy: str,
    means: Mapping[str, float],
    stds: Mapping[str, float],
) -> list[list[float]]:
    mat: list[list[float]] = []
    for row in rows:
        vec: list[float] = []
        for fid in feature_ids:
            raw = row.get(fid)
            finite = raw is not None and math.isfinite(float(raw))
            if na_strategy == "standardized_neutral":
                sd = float(stds.get(fid, 0.0))
                if not finite or sd <= 0.0:
                    vec.append(0.0)
                else:
                    vec.append((float(raw) - float(means.get(fid, 0.0))) / sd)
            elif na_strategy == "neutral_imputation":
                vec.append(float(raw) if finite else float(means.get(fid, 0.0)))
            else:
                vec.append(float(raw) if finite else 0.0)
        mat.append(vec)
    return mat


def _score_m2_groups(
    rows: Sequence[dict[str, float | None]],
    m2_groups: Mapping[str, Sequence[str]],
    rw: Mapping[str, float],
    na_strategy: str,
    means: Mapping[str, float],
    stds: Mapping[str, float],
    model_mod: Any,
) -> list[list[float]]:
    g1_ids = list(m2_groups["pay_career"])
    g2_ids = list(m2_groups["behaviour_context"])

    def _subscore(g_ids: Sequence[str]) -> list[float]:
        if not g_ids:
            return [0.0] * len(rows)
        g_rows = [{fid: r.get(fid) for fid in g_ids} for r in rows]
        g_rw = {fid: float(rw[fid]) for fid in g_ids}
        g_means = {fid: float(means.get(fid, 0.0)) for fid in g_ids}
        g_stds = {fid: float(stds.get(fid, 0.0)) for fid in g_ids}
        return model_mod.score_linear_model(
            g_rows,
            g_rw,
            na_strategy=na_strategy,
            max_weights=g_rw,
            feature_means=g_means,
            feature_stds=g_stds,
        )

    g1 = _subscore(g1_ids)
    g2 = _subscore(g2_ids)
    return [[a, b] for a, b in zip(g1, g2)]


def _fit_m3_prior_weights(
    train_rows: Sequence[dict[str, float | None]],
    y_train: Sequence[int],
    feature_ids: Sequence[str],
    rw: Mapping[str, float],
    na_strategy: str,
    means: Mapping[str, float],
    stds: Mapping[str, float],
    model_mod: Any,
) -> list[float]:
    m1_scores = model_mod.score_linear_model(
        train_rows,
        dict(rw),
        na_strategy=na_strategy,
        max_weights=dict(rw),
        feature_means=dict(means),
        feature_stds=dict(stds),
    )
    cal = fit_calibration_slope(m1_scores, y_train)
    scale = float(cal["slope"]) if float(cal["slope"]) > 1e-6 else 0.1
    return [scale * float(rw[fid]) for fid in feature_ids]


def _select_m3_lambda_inner(
    inner_train_data: Sequence[tuple[list[dict[str, float | None]], list[int], list[dict[str, float | None]], list[int], list[int]]],
    feature_ids: Sequence[str],
    rw: Mapping[str, float],
    na_strategy: str,
    lambda_grid: Sequence[float],
    n_train_total: int,
    y_train_all: Sequence[int],
    model_mod: Any,
) -> float:
    # Precompute fold matrices and prior weights once across the lambda grid (identical math).
    prepped_folds: list[tuple[list[list[float]], list[int], list[list[float]], list[float], list[int]]] = []
    for in_tr_rows, in_y_tr, in_va_rows, _, in_va_idx in inner_train_data:
        means, stds = model_mod.compute_feature_stats(in_tr_rows, feature_ids)
        x_tr = _build_feature_matrix(in_tr_rows, feature_ids, na_strategy, means, stds)
        x_va = _build_feature_matrix(in_va_rows, feature_ids, na_strategy, means, stds)
        w_prior = _fit_m3_prior_weights(
            in_tr_rows, in_y_tr, feature_ids, rw, na_strategy, means, stds, model_mod
        )
        prepped_folds.append((x_tr, in_y_tr, x_va, w_prior, in_va_idx))

    best_lam = float(lambda_grid[0])
    best_key: tuple[float, float, float] | None = None

    for raw_lam in lambda_grid:
        lam = float(raw_lam)
        oof_p = [0.0] * n_train_total
        for x_tr, in_y_tr, x_va, w_prior, in_va_idx in prepped_folds:
            fit = fit_logistic_newton(
                x_tr,
                in_y_tr,
                ridge_lambda=lam,
                prior_weights=w_prior,
                fit_intercept=True,
                non_negative=False,
            )
            p_va = predict_logistic_proba(x_va, fit["intercept"], fit["weights"])
            for local_i, p_val in zip(in_va_idx, p_va):
                oof_p[local_i] = p_val

        bs = brier_score(y_train_all, oof_p)
        auc_val = delong_auc_ci(y_train_all, oof_p)["auc"]
        # Minimize Brier; break ties with higher AUC, then larger lambda (stronger prior shrinkage)
        cand_key = (-bs, auc_val, lam)
        if best_key is None or cand_key > best_key:
            best_key = cand_key
            best_lam = lam

    return best_lam


def _fit_and_predict_single(
    train_rows: Sequence[dict[str, float | None]],
    y_train: Sequence[int],
    val_rows: Sequence[dict[str, float | None]],
    *,
    model_family: str,
    na_strategy: str,
    feature_ids: Sequence[str],
    rw: Mapping[str, float],
    m2_groups: Mapping[str, Sequence[str]],
    m0_config: Mapping[str, Any],
    ridge_lambda: float | None,
    model_mod: Any,
) -> dict[str, Any]:
    means, stds = model_mod.compute_feature_stats(train_rows, feature_ids)

    if model_family == "M1":
        s_tr = model_mod.score_linear_model(
            train_rows,
            dict(rw),
            na_strategy=na_strategy,
            max_weights=dict(rw),
            feature_means=means,
            feature_stds=stds,
        )
        cal = fit_calibration_slope(s_tr, y_train)
        s_va = model_mod.score_linear_model(
            val_rows,
            dict(rw),
            na_strategy=na_strategy,
            max_weights=dict(rw),
            feature_means=means,
            feature_stds=stds,
        )
        b0 = float(cal["intercept"])
        slope = float(cal["slope"])
        lp_va = [b0 + slope * s for s in s_va]
        p_va = [_sigmoid(lp) for lp in lp_va]
        return {
            "val_probs": p_va,
            "val_lps": lp_va,
            "df_eff": 1.0,
            "sign_flags": {"slope": slope > 0.0},
            "m0_diag": None,
        }

    if model_family == "M0":
        m0_state = model_mod.fit_m0_weights(
            train_rows,
            list(feature_ids),
            dict(rw),
            max_iter=int(m0_config.get("power_iter_max_steps", model_mod.M0_DEFAULT_MAX_ITER)),
            tol=float(m0_config.get("power_iter_tol", model_mod.M0_DEFAULT_TOL)),
            min_positive=int(m0_config.get("min_positive_loadings", model_mod.M0_MIN_POSITIVE_LOADINGS)),
        )
        s_tr = model_mod.score_m0(train_rows, m0_state)
        cal = fit_calibration_slope(s_tr, y_train)
        s_va = model_mod.score_m0(val_rows, m0_state)
        b0 = float(cal["intercept"])
        slope = float(cal["slope"])
        lp_va = [b0 + slope * s for s in s_va]
        p_va = [_sigmoid(lp) for lp in lp_va]
        return {
            "val_probs": p_va,
            "val_lps": lp_va,
            "df_eff": 1.0,
            "sign_flags": {"slope": slope > 0.0},
            "m0_diag": {
                "var_explained_pct": float(m0_state["var_explained_pct"]),
                "clamped_features": list(m0_state["clamped_features"]),
                "max_feature_energy_share": float(m0_state["max_feature_energy_share"]),
                "active_loadings_gt_0_10": int(m0_state["active_loadings_gt_0_10"]),
                "fallback_used": bool(m0_state["fallback_used"]),
            },
        }

    if model_family == "M2":
        x_tr = _score_m2_groups(train_rows, m2_groups, rw, na_strategy, means, stds, model_mod)
        x_va = _score_m2_groups(val_rows, m2_groups, rw, na_strategy, means, stds, model_mod)
        fit = fit_logistic_newton(
            x_tr, y_train, ridge_lambda=0.0, fit_intercept=True, non_negative=True
        )
        b0 = float(fit["intercept"])
        w = [float(v) for v in fit["weights"]]
        lp_va = [b0 + sum(xi * wi for xi, wi in zip(row, w)) for row in x_va]
        p_va = [_sigmoid(lp) for lp in lp_va]
        return {
            "val_probs": p_va,
            "val_lps": lp_va,
            "df_eff": float(fit["df_eff"]),
            "sign_flags": {
                "pay_career": w[0] >= 0.0,
                "behaviour_context": w[1] >= 0.0,
            },
            "m0_diag": None,
        }

    if model_family == "M3":
        lam = float(ridge_lambda if ridge_lambda is not None else 1.0)
        x_tr = _build_feature_matrix(train_rows, feature_ids, na_strategy, means, stds)
        x_va = _build_feature_matrix(val_rows, feature_ids, na_strategy, means, stds)
        w_prior = _fit_m3_prior_weights(
            train_rows, y_train, feature_ids, rw, na_strategy, means, stds, model_mod
        )
        fit = fit_logistic_newton(
            x_tr,
            y_train,
            ridge_lambda=lam,
            prior_weights=w_prior,
            fit_intercept=True,
            non_negative=False,
        )
        b0 = float(fit["intercept"])
        w = [float(v) for v in fit["weights"]]
        lp_va = [b0 + sum(xi * wi for xi, wi in zip(row, w)) for row in x_va]
        p_va = [_sigmoid(lp) for lp in lp_va]
        return {
            "val_probs": p_va,
            "val_lps": lp_va,
            "df_eff": float(fit["df_eff"]),
            "sign_flags": {fid: (wj >= 0.0) for fid, wj in zip(feature_ids, w)},
            "m0_diag": None,
        }

    raise HarnessError(f"Unsupported model_family: {model_family!r}")


def _aggregate_sign_stability(sign_records: Sequence[Mapping[str, bool]]) -> tuple[float, dict[str, float]]:
    if not sign_records:
        return 0.0, {}
    keys = list(sign_records[0].keys())
    n_folds = len(sign_records)
    by_feat: dict[str, float] = {}
    for k in keys:
        ok = sum(1 for rec in sign_records if rec.get(k, False))
        by_feat[k] = (ok / n_folds) * 100.0
    min_pct = min(by_feat.values()) if by_feat else 0.0
    return min_pct, by_feat


def _aggregate_m0_stats(
    m0_records: Sequence[Mapping[str, Any]],
    min_active_loadings: int,
) -> dict[str, Any]:
    if not m0_records:
        return {
            "var_explained_pct": None,
            "clamped_features": [],
            "max_feature_energy_share": None,
            "max_feature_energy_share_max": None,
            "active_loadings_gt_0_10": None,
            "active_fold_pct": None,
        }
    n = len(m0_records)
    var_pct = sum(float(r["var_explained_pct"]) for r in m0_records) / n
    energy_vals = [float(r["max_feature_energy_share"]) for r in m0_records]
    active_vals = [int(r["active_loadings_gt_0_10"]) for r in m0_records]
    clamped = sorted({fid for r in m0_records for fid in r.get("clamped_features", [])})
    active_ok = sum(
        1
        for r in m0_records
        if not r.get("fallback_used", False)
        and int(r["active_loadings_gt_0_10"]) >= min_active_loadings
    )
    return {
        "var_explained_pct": var_pct,
        "clamped_features": clamped,
        "max_feature_energy_share": sum(energy_vals) / n,
        "max_feature_energy_share_max": max(energy_vals),
        "active_loadings_gt_0_10": sum(active_vals) / n,
        "active_fold_pct": (active_ok / n) * 100.0,
    }


def evaluate_attempt_eligibility(
    metrics: Mapping[str, Any],
    prereg: Mapping[str, Any],
    *,
    horizon_days: int | None = None,
    model_family: str | None = None,
) -> tuple[bool, list[str]]:
    """Evaluate eligibility gate from preregistration.json on an attempt or inner-CV summary."""
    gate = prereg["eligibility_gate"]
    riley_map = prereg["riley_budget"]

    h = int(horizon_days if horizon_days is not None else metrics["horizon_days"])
    fam = str(model_family if model_family is not None else metrics["model_family"])
    reasons: list[str] = []

    ci = metrics.get("oof_auc_ci95")
    ci_low = float(ci[0]) if isinstance(ci, (list, tuple)) and len(ci) >= 1 and ci[0] is not None else 0.0
    if ci_low <= float(gate["oof_auc_ci95_low_min"]):
        reasons.append(f"oof_auc_ci95_low={ci_low:.4f} <= {gate['oof_auc_ci95_low_min']}")

    sign_pct = metrics.get("sign_stability_min_pct")
    if sign_pct is None or float(sign_pct) < float(gate["sign_stability_min_pct"]):
        reasons.append(
            f"sign_stability_min_pct={sign_pct} < {gate['sign_stability_min_pct']}"
        )

    budget = float(riley_map[str(h)])
    df_mean = metrics.get("df_eff_mean")
    if df_mean is None or float(df_mean) > budget:
        reasons.append(f"df_eff_mean={df_mean} > riley_budget[{h}]={budget}")

    if fam == "M0":
        energy = metrics.get("m0_max_feature_energy_share")
        if energy is None or float(energy) > float(gate["m0_max_feature_energy_share"]):
            reasons.append(
                f"m0_max_feature_energy_share={energy} > {gate['m0_max_feature_energy_share']}"
            )
        active_pct = metrics.get("m0_active_fold_pct")
        if active_pct is None or float(active_pct) < float(gate["m0_min_active_fold_pct"]):
            reasons.append(
                f"m0_active_fold_pct={active_pct} < {gate['m0_min_active_fold_pct']}"
            )

    return len(reasons) == 0, reasons


def _resolve_dynamic_na_for_exp09(existing: Sequence[Mapping[str, Any]]) -> str:
    m1_180 = [
        e
        for e in existing
        if e.get("horizon_days") == 180
        and e.get("model_family") == "M1"
        and e.get("survey_scope") == "aggregate_only"
    ]
    if not m1_180:
        raise AttemptRefusedError(
            "EXP-09 requires at least one 180d M1 attempt (EXP-01..EXP-03) to be logged first"
        )
    elig = [e for e in m1_180 if e.get("eligible")]
    pool = elig if elig else m1_180
    na_order = {
        "unscaled": 0,
        "applicable_normalized": 1,
        "neutral_imputation": 2,
        "standardized_neutral": 3,
    }
    best = max(
        pool,
        key=lambda e: (
            float(e.get("oof_auc") or 0.0),
            -float(e.get("oof_brier") or 1.0),
            -na_order.get(str(e.get("na_strategy")), 99),
        ),
    )
    return str(best["na_strategy"])


def _resolve_attempt_config(
    attempt_id: str,
    prereg: Mapping[str, Any],
    existing: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    attempts = prereg.get("attempts") or []
    spec_map = {str(a["attempt_id"]): a for a in attempts}
    if attempt_id not in spec_map:
        raise AttemptRefusedError(f"Attempt {attempt_id!r} is not in preregistration.json")

    max_attempts = int(prereg["max_attempts"])
    if len(existing) >= max_attempts:
        raise AttemptRefusedError(
            f"Hard cap reached ({len(existing)} >= {max_attempts}); 13th attempt {attempt_id!r} refused (FR-18)"
        )
    if any(e.get("attempt_id") == attempt_id for e in existing):
        raise AttemptRefusedError(f"Attempt {attempt_id!r} already exists in experiments.jsonl")

    spec = dict(spec_map[attempt_id])
    survey_scope = str(spec["survey_scope"])
    prereg_family = str(spec["model_family"])

    if attempt_id == "EXP-09" or spec.get("na_strategy") == "preselected_from_180d_m1":
        na_strategy = _resolve_dynamic_na_for_exp09(existing)
    elif spec.get("na_strategy") == "inherit_default_winner":
        na_strategy = "inherit_default_winner"
    else:
        na_strategy = str(spec["na_strategy"])

    if survey_scope == "identified_opt_in" or spec.get("on_default_winner"):
        from harness.select import select_from_entries

        sel = select_from_entries(existing, prereg)
        if sel["status"] != "selected" or sel["winner"] is None:
            raise AttemptRefusedError(
                f"{attempt_id} requires an eligible default winner first (current status={sel['status']!r})"
            )
        winner = sel["winner"]
        horizon_days = int(sel["frozen_horizon"])
        model_family = str(winner["model_family"])
        na_strategy = str(winner["na_strategy"])
        riley_budget = float(prereg["riley_budget"][str(horizon_days)])
        survey_identified = True
        feature_ids = list(DEFAULT_FEATURE_IDS) + list(SURVEY_FEATURE_IDS)
    else:
        horizon_days = int(spec["horizon_days"])
        model_family = prereg_family
        riley_budget = float(prereg["riley_budget"][str(horizon_days)])
        survey_identified = False
        feature_ids = list(DEFAULT_FEATURE_IDS)

    if na_strategy not in VALID_NA_STRATEGIES:
        raise AttemptRefusedError(f"Invalid resolved na_strategy {na_strategy!r} for {attempt_id}")

    return {
        "attempt_id": attempt_id,
        "horizon_days": horizon_days,
        "survey_scope": survey_scope,
        "survey_identified": survey_identified,
        "model_family": model_family,
        "prereg_model_family": prereg_family,
        "na_strategy": na_strategy,
        "lambda_grid": spec.get("lambda_grid"),
        "riley_budget": riley_budget,
        "feature_ids": feature_ids,
        "description": spec.get("description", ""),
    }


def _run_inner_cv(
    *,
    train_eids: Sequence[str],
    y_train: Sequence[int],
    active_tables: Mapping[str, list[dict[str, Any]]],
    indexed_tables: Mapping[str, Any],
    as_of_date: datetime.date,
    survey_identified: bool,
    inner_folds: int,
    inner_seed: int,
    model_family: str,
    na_strategy: str,
    feature_ids: Sequence[str],
    rw: Mapping[str, float],
    m2_groups: Mapping[str, Sequence[str]],
    m0_config: Mapping[str, Any],
    lambda_grid: Sequence[float] | None,
    prereg: Mapping[str, Any],
    horizon_days: int,
    features_mod: Any,
    model_mod: Any,
) -> tuple[dict[str, Any], float | None]:
    n_train = len(train_eids)
    eff_folds = min(inner_folds, n_train)
    if eff_folds < 2:
        raise HarnessError("Outer training fold too small for inner CV")

    inner_splits = stratified_kfold_splits(
        y_train, n_splits=eff_folds, n_repeats=1, seed=inner_seed
    )[0]

    prepared_inner: list[
        tuple[
            list[dict[str, float | None]],
            list[int],
            list[dict[str, float | None]],
            list[int],
            list[int],
        ]
    ] = []

    for in_tr_idx, in_va_idx in inner_splits:
        in_tr_eids = [train_eids[i] for i in in_tr_idx]
        in_va_eids = [train_eids[i] for i in in_va_idx]
        in_tr_tables = _subset_tables(active_tables, in_tr_eids, indexed_tables)
        in_va_tables = _subset_tables(active_tables, in_va_eids, indexed_tables)
        in_tr_feat = features_mod.compute_features(
            in_tr_tables, as_of_date, survey_identified=survey_identified, fitted_params=None
        )
        in_va_feat = features_mod.compute_features(
            in_va_tables,
            as_of_date,
            survey_identified=survey_identified,
            fitted_params=in_tr_feat.fitted_params,
        )
        in_tr_rows = [in_tr_feat.rows[eid] for eid in in_tr_eids]
        in_va_rows = [in_va_feat.rows[eid] for eid in in_va_eids]
        in_y_tr = [y_train[i] for i in in_tr_idx]
        in_y_va = [y_train[i] for i in in_va_idx]
        prepared_inner.append((in_tr_rows, in_y_tr, in_va_rows, in_y_va, list(in_va_idx)))

    selected_lam: float | None = None
    if model_family == "M3":
        grid = list(lambda_grid or [0.5, 1, 2, 4, 8, 16, 32, 64])
        selected_lam = _select_m3_lambda_inner(
            prepared_inner,
            feature_ids,
            rw,
            na_strategy,
            grid,
            n_train,
            y_train,
            model_mod,
        )

    inner_oof_p = [0.0] * n_train
    inner_fold_aucs: list[float | None] = []
    inner_fold_briers: list[float] = []
    inner_dfs: list[float] = []
    inner_signs: list[dict[str, bool]] = []
    inner_m0s: list[dict[str, Any]] = []

    for in_tr_rows, in_y_tr, in_va_rows, in_y_va, in_va_idx in prepared_inner:
        res = _fit_and_predict_single(
            in_tr_rows,
            in_y_tr,
            in_va_rows,
            model_family=model_family,
            na_strategy=na_strategy,
            feature_ids=feature_ids,
            rw=rw,
            m2_groups=m2_groups,
            m0_config=m0_config,
            ridge_lambda=selected_lam,
            model_mod=model_mod,
        )
        p_va = res["val_probs"]
        for local_i, p_val in zip(in_va_idx, p_va):
            inner_oof_p[local_i] = p_val
        if 0 < sum(in_y_va) < len(in_y_va):
            inner_fold_aucs.append(float(delong_auc_ci(in_y_va, p_va)["auc"]))
        else:
            inner_fold_aucs.append(None)
        inner_fold_briers.append(float(brier_score(in_y_va, p_va)))
        inner_dfs.append(float(res["df_eff"]))
        inner_signs.append(res["sign_flags"])
        if res["m0_diag"] is not None:
            inner_m0s.append(res["m0_diag"])

    if 0 < sum(y_train) < len(y_train):
        in_dl = delong_auc_ci(y_train, inner_oof_p)
        in_auc = float(in_dl["auc"])
        in_ci = [float(in_dl["ci_low"]), float(in_dl["ci_high"])]
    else:
        in_auc = 0.5
        in_ci = [0.0, 1.0]
    in_brier = float(brier_score(y_train, inner_oof_p))
    in_sign_min, _ = _aggregate_sign_stability(inner_signs)
    in_df_mean = sum(inner_dfs) / len(inner_dfs)

    min_act_cfg = int(
        prereg["eligibility_gate"].get("m0_min_active_loadings_gt_0_10", 3)
    )
    in_m0_summary = _aggregate_m0_stats(inner_m0s, min_act_cfg)

    inner_summary: dict[str, Any] = {
        "inner_auc": in_auc,
        "inner_auc_ci95": in_ci,
        "inner_brier": in_brier,
        "inner_sign_stability_min_pct": in_sign_min,
        "inner_df_eff_mean": in_df_mean,
        "inner_m0_max_feature_energy_share": in_m0_summary["max_feature_energy_share"],
        "inner_m0_active_fold_pct": in_m0_summary["active_fold_pct"],
        "inner_fold_aucs": inner_fold_aucs,
        "inner_fold_briers": inner_fold_briers,
        "inner_train_pos_rate": sum(y_train) / n_train,
    }
    in_elig, _ = evaluate_attempt_eligibility(
        {
            "oof_auc_ci95": in_ci,
            "sign_stability_min_pct": in_sign_min,
            "df_eff_mean": in_df_mean,
            "m0_max_feature_energy_share": in_m0_summary["max_feature_energy_share"],
            "m0_active_fold_pct": in_m0_summary["active_fold_pct"],
        },
        prereg,
        horizon_days=horizon_days,
        model_family=model_family,
    )
    inner_summary["inner_eligible"] = in_elig
    return inner_summary, selected_lam


def _append_log_line(log_path: Path, entry: Mapping[str, Any]) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


def run_attempt(
    attempt_id: str,
    *,
    input_path: str | Path,
    as_of: str | datetime.date | None = None,
    prereg_path: str | Path = DEFAULT_PREREG_PATH,
    hashes_path: str | Path = DEFAULT_HASHES_PATH,
    log_path: str | Path = DEFAULT_LOG_PATH,
    aliases_path: str | Path = DEFAULT_ALIASES_PATH,
    fixture_mapping_path: str | Path = DEFAULT_FIXTURE_MAPPING_PATH,
    exclude_ids_path: str | Path | None = None,
) -> dict[str, Any]:
    """Execute one pre-registered attempt on a labeled workbook and append one hash-chained line."""
    # 1. Verify pre-registration & holdout hashes lock BEFORE reading any workbook.
    prereg, lock = load_verified_preregistration(prereg_path, hashes_path)

    # 2. Verify existing hash-chained log & enforce cap/uniqueness/dynamic prerequisites.
    log_file = Path(log_path)
    existing = verify_experiments_log(log_file)
    cfg = _resolve_attempt_config(attempt_id, prereg, existing)

    as_of_date = parse_as_of_date(as_of if as_of is not None else prereg["as_of_date"])

    # 3. Load & as-of-cut workbook through shared engine (no real data leakage).
    engine = load_engine()
    xlsx_mod = engine["xlsx"]
    mapping_mod = engine["mapping"]
    load_mod = engine["load"]
    cut_mod = engine["cut"]
    quality_mod = engine["quality"]
    features_mod = engine["features"]
    model_mod = engine["model"]
    canonical_sha256 = engine["canonical"].canonical_sha256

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
    loaded = load_mod.load_tables(
        wb_data,
        mapping_res,
        exclude_ids=exclude_ids,
        include_labels=True,
        survey_identified=cfg["survey_identified"],
    )
    cut_res = cut_mod.apply_as_of_cut(loaded, as_of_date)
    quality_res = quality_mod.run_quality_audit(
        cut_res,
        loaded_raw_tables=loaded.tables,
        include_labels_check=True,
        labels=loaded.labels,
    )

    active_eids = list(quality_res.active_employee_ids)
    n_active = len(active_eids)
    if n_active == 0:
        raise HarnessError("Workbook contains zero active scored employees after on-leave exclusion")

    horizon_days = cfg["horizon_days"]
    label_info = extract_voluntary_labels(
        active_eids, loaded.labels, horizon_days, as_of=as_of_date
    )
    y = label_info["y"]
    if sum(y) == 0 or sum(y) == n_active:
        raise HarnessError("Voluntary exit labels must contain both positives and negatives")

    # 4. Shared repeated stratified outer CV splits
    cv_cfg = prereg["cv"]
    outer_folds = int(cv_cfg["outer_folds"])
    outer_repeats = int(cv_cfg["outer_repeats"])
    inner_folds = int(cv_cfg["inner_folds"])
    seed = int(prereg["seed"])

    outer_splits = stratified_kfold_splits(
        y, n_splits=outer_folds, n_repeats=outer_repeats, seed=seed
    )

    feature_ids = cfg["feature_ids"]
    rw = resolve_research_weights(prereg["research_weights"], feature_ids)
    m2_groups = build_m2_groups(prereg, feature_ids)
    m0_config = dict(prereg.get("m0_config") or {})
    indexed_tables = _index_active_tables(quality_res.active_tables)

    p_sum = [0.0] * n_active
    lp_sum = [0.0] * n_active
    repeat_metrics: list[dict[str, Any]] = []
    outer_fold_records: list[dict[str, Any]] = []
    all_dfs: list[float] = []
    all_signs: list[dict[str, bool]] = []
    all_m0s: list[dict[str, Any]] = []
    selected_lambdas: list[float] = []

    for rep_idx, rep_folds in enumerate(outer_splits):
        rep_p = [0.0] * n_active
        for fold_idx, (train_idx, val_idx) in enumerate(rep_folds):
            train_eids = [active_eids[i] for i in train_idx]
            val_eids = [active_eids[i] for i in val_idx]
            y_train = [y[i] for i in train_idx]
            y_val = [y[i] for i in val_idx]

            inner_seed = seed + rep_idx * 1000 + fold_idx
            inner_summary, selected_lam = _run_inner_cv(
                train_eids=train_eids,
                y_train=y_train,
                active_tables=quality_res.active_tables,
                indexed_tables=indexed_tables,
                as_of_date=as_of_date,
                survey_identified=cfg["survey_identified"],
                inner_folds=inner_folds,
                inner_seed=inner_seed,
                model_family=cfg["model_family"],
                na_strategy=cfg["na_strategy"],
                feature_ids=feature_ids,
                rw=rw,
                m2_groups=m2_groups,
                m0_config=m0_config,
                lambda_grid=cfg["lambda_grid"],
                prereg=prereg,
                horizon_days=horizon_days,
                features_mod=features_mod,
                model_mod=model_mod,
            )

            # Strict in-fold preprocessing for outer train -> outer val
            train_tables = _subset_tables(quality_res.active_tables, train_eids, indexed_tables)
            val_tables = _subset_tables(quality_res.active_tables, val_eids, indexed_tables)
            train_feat = features_mod.compute_features(
                train_tables,
                as_of_date,
                survey_identified=cfg["survey_identified"],
                fitted_params=None,
            )
            val_feat = features_mod.compute_features(
                val_tables,
                as_of_date,
                survey_identified=cfg["survey_identified"],
                fitted_params=train_feat.fitted_params,
            )
            train_rows = [train_feat.rows[eid] for eid in train_eids]
            val_rows = [val_feat.rows[eid] for eid in val_eids]

            fit_res = _fit_and_predict_single(
                train_rows,
                y_train,
                val_rows,
                model_family=cfg["model_family"],
                na_strategy=cfg["na_strategy"],
                feature_ids=feature_ids,
                rw=rw,
                m2_groups=m2_groups,
                m0_config=m0_config,
                ridge_lambda=selected_lam,
                model_mod=model_mod,
            )
            val_probs = fit_res["val_probs"]
            val_lps = fit_res["val_lps"]

            for idx_pos, p_v, lp_v in zip(val_idx, val_probs, val_lps):
                rep_p[idx_pos] = p_v
                p_sum[idx_pos] += p_v
                lp_sum[idx_pos] += lp_v

            fold_auc = (
                float(delong_auc_ci(y_val, val_probs)["auc"])
                if 0 < sum(y_val) < len(y_val)
                else None
            )
            fold_brier = float(brier_score(y_val, val_probs))

            all_dfs.append(float(fit_res["df_eff"]))
            all_signs.append(fit_res["sign_flags"])
            if fit_res["m0_diag"] is not None:
                all_m0s.append(fit_res["m0_diag"])
            if selected_lam is not None:
                selected_lambdas.append(float(selected_lam))

            outer_fold_records.append(
                {
                    "repeat": rep_idx,
                    "fold": fold_idx,
                    "val_indices": list(val_idx),
                    "val_y": list(y_val),
                    "val_probs": [float(v) for v in val_probs],
                    "val_lps": [float(v) for v in val_lps],
                    "val_auc": fold_auc,
                    "val_brier": fold_brier,
                    "df_eff": float(fit_res["df_eff"]),
                    "selected_lambda": selected_lam,
                    "inner_summary": inner_summary,
                }
            )

        rep_dl = delong_auc_ci(y, rep_p)
        rep_bs = float(brier_score(y, rep_p))
        repeat_metrics.append(
            {
                "repeat": rep_idx,
                "auc": float(rep_dl["auc"]),
                "se": float(rep_dl["se"]),
                "brier": rep_bs,
            }
        )

    # 5. Aggregate OOF summary metrics without repeat-bagging inflation
    p_oof_mean = [s / outer_repeats for s in p_sum]
    lp_oof_mean = [s / outer_repeats for s in lp_sum]

    oof_auc = sum(r["auc"] for r in repeat_metrics) / outer_repeats
    oof_se = float(statistics.median(r["se"] for r in repeat_metrics))
    z_crit = statistics.NormalDist().inv_cdf(0.975)
    oof_ci_low = max(0.0, oof_auc - z_crit * oof_se)
    oof_ci_high = min(1.0, oof_auc + z_crit * oof_se)
    oof_brier = sum(r["brier"] for r in repeat_metrics) / outer_repeats
    p_bar = sum(y) / n_active
    bs_ref = p_bar * (1.0 - p_bar)
    oof_bss = (1.0 - oof_brier / bs_ref) if bs_ref > 0.0 else 0.0

    oof_cal_in_large = (sum(p_oof_mean) / sum(y)) if sum(y) > 0 else None
    oof_cal_fit = fit_calibration_slope(lp_oof_mean, y)
    oof_cal_slope = float(oof_cal_fit["slope"])

    sign_min_pct, sign_by_feat = _aggregate_sign_stability(all_signs)
    df_eff_mean = sum(all_dfs) / len(all_dfs)
    df_eff_max = max(all_dfs)

    min_act_cfg = int(
        prereg["eligibility_gate"].get("m0_min_active_loadings_gt_0_10", 3)
    )
    m0_summary = _aggregate_m0_stats(all_m0s, min_act_cfg)

    # 6. FR-41 band ordering & naive baseline diagnostics on OOF predictions/features
    band_res = model_mod.assign_risk_bands(p_oof_mean)
    band_ordering = check_band_ordering(band_res.bands, y)

    full_feat = features_mod.compute_features(
        quality_res.active_tables,
        as_of_date,
        survey_identified=cfg["survey_identified"],
        fitted_params=None,
    )
    naive_cols = {
        fid: [full_feat.rows[eid].get(fid) for eid in active_eids]
        for fid in feature_ids
    }
    naive_baselines = naive_single_feature_baselines(naive_cols, y)

    summary_for_gate = {
        "oof_auc_ci95": [oof_ci_low, oof_ci_high],
        "sign_stability_min_pct": sign_min_pct,
        "df_eff_mean": df_eff_mean,
        "m0_max_feature_energy_share": m0_summary["max_feature_energy_share"],
        "m0_active_fold_pct": m0_summary["active_fold_pct"],
    }
    eligible, eligibility_reasons = evaluate_attempt_eligibility(
        summary_for_gate,
        prereg,
        horizon_days=horizon_days,
        model_family=cfg["model_family"],
    )

    prev_hash = existing[-1]["line_hash"] if existing else "GENESIS"
    timestamp_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    entry: dict[str, Any] = {
        "attempt_id": attempt_id,
        "timestamp_utc": timestamp_utc,
        "python_version": ".".join(str(x) for x in sys.version_info[:3]),
        "preregistration_sha256": lock["preregistration_sha256"],
        "d17_holdout_sha256s": lock["holdout_sha256s"],
        "as_of_date": as_of_date.isoformat(),
        "seed": seed,
        "cv": dict(cv_cfg),
        "horizon_days": horizon_days,
        "survey_scope": cfg["survey_scope"],
        "model_family": cfg["model_family"],
        "prereg_model_family": cfg["prereg_model_family"],
        "na_strategy": cfg["na_strategy"],
        "riley_budget": cfg["riley_budget"],
        "feature_ids": feature_ids,
        "n_total_employees": int(quality_res.report["total_employees"]),
        "n_active_scored": n_active,
        "n_on_leave_excluded": int(quality_res.on_leave_count),
        "n_voluntary_events": int(label_info["n_voluntary"]),
        "n_involuntary_events_in_horizon": int(label_info["n_involuntary_in_horizon"]),
        "n_contract_end_events_in_horizon": int(label_info["n_contract_end_in_horizon"]),
        "quality_report": quality_res.report,
        "label_disagreements": quality_res.report.get("label_check", {}),
        "df_eff_mean": df_eff_mean,
        "df_eff_max": df_eff_max,
        "selected_lambdas": selected_lambdas if selected_lambdas else None,
        "lambda_median": float(statistics.median(selected_lambdas)) if selected_lambdas else None,
        "oof_auc": oof_auc,
        "oof_auc_se": oof_se,
        "oof_auc_ci95": [oof_ci_low, oof_ci_high],
        "oof_brier": oof_brier,
        "oof_brier_skill_score": oof_bss,
        "oof_cal_in_large": oof_cal_in_large,
        "oof_cal_slope": oof_cal_slope,
        "sign_stability_min_pct": sign_min_pct,
        "sign_stability_by_feature": sign_by_feat,
        "m0_pc1_var_explained_pct": m0_summary["var_explained_pct"],
        "m0_clamped_negative_features": m0_summary["clamped_features"],
        "m0_max_feature_energy_share": m0_summary["max_feature_energy_share"],
        "m0_max_feature_energy_share_max": m0_summary["max_feature_energy_share_max"],
        "m0_active_loadings_gt_0_10": m0_summary["active_loadings_gt_0_10"],
        "m0_active_fold_pct": m0_summary["active_fold_pct"],
        "band_ordering": band_ordering,
        "naive_baselines": naive_baselines,
        "eligible": eligible,
        "eligibility_reasons": eligibility_reasons,
        "repeat_metrics": repeat_metrics,
        "outer_folds": outer_fold_records,
        "prev_hash": prev_hash,
    }
    entry["line_hash"] = canonical_sha256(entry)

    _append_log_line(log_file, entry)
    return entry


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_attempt.py",
        description="Run one pre-registered D13 attempt and append to experiments.jsonl",
    )
    parser.add_argument("attempt_id", help="Attempt ID (EXP-01..EXP-12)")
    parser.add_argument("--input", required=True, help="Path to labeled .xlsx workbook")
    parser.add_argument("--as-of", default=None, help="ISO as-of date (default from preregistration)")
    parser.add_argument("--prereg", default=str(DEFAULT_PREREG_PATH), help="Path to preregistration.json")
    parser.add_argument("--hashes", default=str(DEFAULT_HASHES_PATH), help="Path to holdout-hashes.json")
    parser.add_argument("--log", default=str(DEFAULT_LOG_PATH), help="Path to experiments.jsonl")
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
        entry = run_attempt(
            args.attempt_id,
            input_path=args.input,
            as_of=args.as_of,
            prereg_path=args.prereg,
            hashes_path=args.hashes,
            log_path=args.log,
            aliases_path=args.aliases,
            fixture_mapping_path=args.fixture_mapping,
            exclude_ids_path=args.exclude_ids,
        )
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

    compact = {
        "status": "ok",
        "attempt_id": entry["attempt_id"],
        "horizon_days": entry["horizon_days"],
        "model_family": entry["model_family"],
        "na_strategy": entry["na_strategy"],
        "n_active_scored": entry["n_active_scored"],
        "n_on_leave_excluded": entry["n_on_leave_excluded"],
        "n_voluntary_events": entry["n_voluntary_events"],
        "oof_auc": entry["oof_auc"],
        "oof_auc_ci95": entry["oof_auc_ci95"],
        "oof_brier": entry["oof_brier"],
        "oof_cal_slope": entry["oof_cal_slope"],
        "df_eff_mean": entry["df_eff_mean"],
        "sign_stability_min_pct": entry["sign_stability_min_pct"],
        "eligible": entry["eligible"],
        "eligibility_reasons": entry["eligibility_reasons"],
        "label_disagreements": entry["label_disagreements"],
        "band_ordering_passed": entry["band_ordering"]["passed"],
        "line_hash": entry["line_hash"],
    }
    sys.stdout.write(json.dumps(compact, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
