"""Pure-stdlib core scoring, M0 PCA power iteration, calibration, and D30 banding math."""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from hr_insight.canonical import canonical_sha256
from hr_insight.features import SIGNAL_REGISTRY, FeatureResult

M0_DEFAULT_TOL: float = 1e-10
M0_DEFAULT_MAX_ITER: int = 500
M0_MIN_POSITIVE_LOADINGS: int = 3

_VALID_NA_STRATEGIES: frozenset[str] = frozenset(
    {
        "unscaled",
        "applicable_normalized",
        "neutral_imputation",
        "standardized_neutral",
    }
)


@dataclass(frozen=True)
class BandAssignment:
    """Result of D30 lower-tie risk-band assignment across scored employees."""

    bands: tuple[str, ...]
    high_threshold: float | None
    medium_threshold: float | None
    ties_placed_lower_high: int
    ties_placed_lower_medium: int
    top_tie_banner: bool
    counts: dict[str, int]


def _sigmoid(x: float) -> float:
    if x >= 0.0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def _resolve_weights(
    weights: Mapping[str, float],
    feature_keys: Sequence[str],
) -> dict[str, float]:
    """Resolve weights, mapping preregistration S4_base + S4_sa_bonus onto S4 if needed."""
    key_set = set(feature_keys)
    resolved: dict[str, float] = {}
    for fid in feature_keys:
        if fid in weights:
            resolved[fid] = float(weights[fid])
        elif fid == "S4" and ("S4_base" in weights or "S4_sa_bonus" in weights):
            resolved[fid] = float(weights.get("S4_base", 0.0)) + float(
                weights.get("S4_sa_bonus", 0.0)
            )
    for k, v in weights.items():
        if k in key_set or k not in ("S4_base", "S4_sa_bonus") or "S4" not in key_set:
            if k not in resolved and k in key_set:
                resolved[k] = float(v)
    if not feature_keys:
        return {k: float(v) for k, v in weights.items()}
    return resolved


def compute_feature_stats(
    feature_rows: Sequence[Mapping[str, float | None]],
    feature_ids: Sequence[str],
) -> tuple[dict[str, float], dict[str, float]]:
    """Compute per-feature sample mean and sample SD (ddof=1) over non-missing finite values."""
    means: dict[str, float] = {}
    stds: dict[str, float] = {}
    for fid in feature_ids:
        vals: list[float] = []
        for row in feature_rows:
            raw = row.get(fid)
            if raw is not None:
                fval = float(raw)
                if math.isfinite(fval):
                    vals.append(fval)
        if not vals:
            means[fid] = 0.0
            stds[fid] = 0.0
        elif len(vals) == 1:
            means[fid] = vals[0]
            stds[fid] = 0.0
        else:
            m = sum(vals) / len(vals)
            var = sum((v - m) ** 2 for v in vals) / (len(vals) - 1)
            means[fid] = m
            stds[fid] = math.sqrt(var) if var > 0.0 else 0.0
    return means, stds


def _normalize_nonneg(vec: Sequence[float]) -> list[float]:
    clamped = [max(0.0, float(x)) for x in vec]
    norm = math.sqrt(sum(x * x for x in clamped))
    if norm <= 0.0:
        n = len(clamped)
        return [1.0 / math.sqrt(n) for _ in clamped] if n > 0 else []
    return [x / norm for x in clamped]


def fit_m0_weights(
    feature_rows: Sequence[dict[str, float | None]],
    feature_ids: Sequence[str],
    research_weights: dict[str, float],
    *,
    max_iter: int = M0_DEFAULT_MAX_ITER,
    tol: float = M0_DEFAULT_TOL,
    min_positive: int = M0_MIN_POSITIVE_LOADINGS,
) -> dict[str, Any]:
    """Fit label-free non-negative PC1 (M0) weights and standardization parameters."""
    if not feature_rows:
        raise ValueError("feature_rows must not be empty")
    if not feature_ids:
        raise ValueError("feature_ids must not be empty")
    if max_iter <= 0:
        raise ValueError("max_iter must be positive")
    if tol <= 0.0:
        raise ValueError("tol must be positive")

    fids = list(feature_ids)
    rw = _resolve_weights(research_weights, fids)
    for fid in fids:
        rw.setdefault(fid, 0.0)

    feature_means, feature_stds = compute_feature_stats(feature_rows, fids)

    # Standardize observed entries and neutral-impute missing entries to 0.0
    z_cols: dict[str, list[float]] = {}
    zero_variance_features: list[str] = []
    active_ids: list[str] = []

    for fid in fids:
        sd = feature_stds[fid]
        mean = feature_means[fid]
        if sd <= 1e-12:
            zero_variance_features.append(fid)
            z_cols[fid] = [0.0] * len(feature_rows)
            continue
        col: list[float] = []
        for row in feature_rows:
            val = row.get(fid)
            if val is None or not math.isfinite(float(val)):
                col.append(0.0)
            else:
                col.append((float(val) - mean) / sd)
        norm_col = math.sqrt(sum(x * x for x in col))
        if norm_col <= 1e-12:
            zero_variance_features.append(fid)
            z_cols[fid] = [0.0] * len(feature_rows)
        else:
            active_ids.append(fid)
            z_cols[fid] = col

    p_act = len(active_ids)
    raw_loadings: dict[str, float] = {fid: 0.0 for fid in fids}
    clamped_features: list[str] = []
    var_explained_pct = 0.0
    fallback_used = False

    if p_act == 0:
        fallback_used = True
        norm_rw = _normalize_nonneg([rw[f] for f in fids])
        weights = dict(zip(fids, norm_rw))
    else:
        # Build p_act x p_act sample correlation matrix of imputed standardized columns
        col_vecs = [z_cols[f] for f in active_ids]
        col_norms = [math.sqrt(sum(x * x for x in c)) for c in col_vecs]
        corr: list[list[float]] = [[0.0] * p_act for _ in range(p_act)]
        for i in range(p_act):
            corr[i][i] = 1.0
            ci = col_vecs[i]
            ni = col_norms[i]
            for j in range(i + 1, p_act):
                cj = col_vecs[j]
                dot_ij = sum(a * b for a, b in zip(ci, cj))
                rij = dot_ij / (ni * col_norms[j])
                corr[i][j] = rij
                corr[j][i] = rij

        # Deterministic power iteration initialized at normalized positive research weights
        v = _normalize_nonneg([rw[f] for f in active_ids])
        for _ in range(max_iter):
            mv = [sum(corr[i][j] * v[j] for j in range(p_act)) for i in range(p_act)]
            norm_mv = math.sqrt(sum(x * x for x in mv))
            if norm_mv <= 1e-15:
                break
            v_next = [x / norm_mv for x in mv]
            if sum(a * b for a, b in zip(v_next, v)) < 0.0:
                v_next = [-x for x in v_next]
            diff = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_next, v)))
            v = v_next
            if diff < tol:
                break

        # Fix global sign to agree with research weights
        rw_active = [max(0.0, rw[f]) for f in active_ids]
        if sum(a * b for a, b in zip(v, rw_active)) < 0.0:
            v = [-x for x in v]

        mv_final = [sum(corr[i][j] * v[j] for j in range(p_act)) for i in range(p_act)]
        lambda_1 = sum(a * b for a, b in zip(v, mv_final))
        var_explained_pct = max(0.0, min(100.0, (lambda_1 / p_act) * 100.0))

        for fid, loading in zip(active_ids, v):
            raw_loadings[fid] = float(loading)
            if loading < 0.0:
                clamped_features.append(fid)

        positive_vals = {
            fid: (float(loading) if loading > 0.0 else 0.0)
            for fid, loading in zip(active_ids, v)
        }
        n_pos = sum(1 for val in positive_vals.values() if val > 0.0)

        if n_pos < min_positive:
            fallback_used = True
            norm_rw = _normalize_nonneg([rw[f] for f in fids])
            weights = dict(zip(fids, norm_rw))
        else:
            pos_vec = [positive_vals.get(f, 0.0) for f in fids]
            norm_pos = math.sqrt(sum(x * x for x in pos_vec))
            weights = {
                f: (positive_vals.get(f, 0.0) / norm_pos if norm_pos > 0.0 else 0.0)
                for f in fids
            }

    # Compute score standardization stats over training cohort
    raw_scores: list[float] = []
    for row_idx in range(len(feature_rows)):
        s_raw = sum(weights[f] * z_cols[f][row_idx] for f in fids)
        raw_scores.append(s_raw)

    n = len(raw_scores)
    score_mean = sum(raw_scores) / n
    if n >= 2:
        s_var = sum((s - score_mean) ** 2 for s in raw_scores) / (n - 1)
        score_sd = math.sqrt(s_var) if s_var > 0.0 else 0.0
    else:
        score_sd = 0.0

    max_feature_energy_share = max((w * w for w in weights.values()), default=0.0)
    active_loadings_gt_0_10 = sum(1 for w in weights.values() if w > 0.10)

    return {
        "feature_ids": fids,
        "weights": weights,
        "raw_loadings": raw_loadings,
        "feature_means": feature_means,
        "feature_stds": feature_stds,
        "score_mean": float(score_mean),
        "score_sd": float(score_sd),
        "var_explained_pct": float(var_explained_pct),
        "clamped_features": clamped_features,
        "zero_variance_features": zero_variance_features,
        "max_feature_energy_share": float(max_feature_energy_share),
        "active_loadings_gt_0_10": int(active_loadings_gt_0_10),
        "fallback_used": fallback_used,
    }


def score_m0(
    feature_rows: Sequence[dict[str, float | None]],
    m0_state: dict[str, Any],
) -> list[float]:
    """Compute standardized M0 scores (mean 0, SD 1 on training cohort) from fitted state."""
    fids: Sequence[str] = m0_state["feature_ids"]
    weights: Mapping[str, float] = m0_state["weights"]
    means: Mapping[str, float] = m0_state["feature_means"]
    stds: Mapping[str, float] = m0_state["feature_stds"]
    zero_var = set(m0_state.get("zero_variance_features") or ())
    score_mean = float(m0_state.get("score_mean", 0.0))
    score_sd = float(m0_state.get("score_sd", 0.0))

    scores: list[float] = []
    for row in feature_rows:
        raw = 0.0
        for fid in fids:
            if fid in zero_var:
                continue
            sd = float(stds.get(fid, 0.0))
            if sd <= 1e-12:
                continue
            val = row.get(fid)
            if val is None or not math.isfinite(float(val)):
                continue
            z = (float(val) - float(means.get(fid, 0.0))) / sd
            raw += float(weights.get(fid, 0.0)) * z
        scores.append((raw - score_mean) / score_sd if score_sd > 1e-12 else 0.0)
    return scores


def score_linear_model(
    feature_rows: Sequence[dict[str, float | None]],
    weights: dict[str, float],
    *,
    na_strategy: str = "unscaled",
    max_weights: dict[str, float] | None = None,
    feature_means: dict[str, float] | None = None,
    feature_stds: dict[str, float] | None = None,
) -> list[float]:
    """Score rows using a linear model under one of the 4 pre-registered NA strategies."""
    if na_strategy not in _VALID_NA_STRATEGIES:
        raise ValueError(f"Unsupported na_strategy: {na_strategy!r}")

    if not feature_rows:
        return []

    sample_keys = list(feature_rows[0].keys())
    w_resolved = _resolve_weights(weights, sample_keys)
    # Include any weight keys not present in row[0] unless they were S4 sub-keys mapped onto S4
    for k, v in weights.items():
        if k not in w_resolved:
            if k in ("S4_base", "S4_sa_bonus") and "S4" in sample_keys:
                continue
            w_resolved[k] = float(v)

    mw_resolved: dict[str, float] | None = None
    if max_weights is not None:
        mw_resolved = _resolve_weights(max_weights, sample_keys)
        for k, v in max_weights.items():
            if k not in mw_resolved:
                if k in ("S4_base", "S4_sa_bonus") and "S4" in sample_keys:
                    continue
                mw_resolved[k] = float(v)

    means = feature_means or {}
    stds = feature_stds or {}
    scores: list[float] = []

    for row in feature_rows:
        if na_strategy == "unscaled":
            total = 0.0
            for fid, w in w_resolved.items():
                val = row.get(fid)
                if val is not None and math.isfinite(float(val)):
                    total += w * float(val)
            scores.append(total)

        elif na_strategy == "applicable_normalized":
            num = 0.0
            denom = 0.0
            denom_map = mw_resolved if mw_resolved is not None else w_resolved
            for fid, w in w_resolved.items():
                val = row.get(fid)
                if val is not None and math.isfinite(float(val)):
                    num += w * float(val)
                    if mw_resolved is not None:
                        denom += float(denom_map.get(fid, 0.0))
                    else:
                        denom += abs(float(w))
            scores.append(num / denom if denom > 0.0 else 0.0)

        elif na_strategy == "neutral_imputation":
            total = 0.0
            for fid, w in w_resolved.items():
                val = row.get(fid)
                if val is None or not math.isfinite(float(val)):
                    imp = float(means.get(fid, 0.0))
                else:
                    imp = float(val)
                total += w * imp
            scores.append(total)

        elif na_strategy == "standardized_neutral":
            total = 0.0
            for fid, w in w_resolved.items():
                val = row.get(fid)
                if val is None or not math.isfinite(float(val)):
                    z = 0.0
                else:
                    m = float(means.get(fid, 0.0))
                    sd = float(stds.get(fid, 1.0)) if feature_stds is not None else 1.0
                    z = (float(val) - m) / sd if sd > 0.0 else 0.0
                total += w * z
            scores.append(total)

    return scores


def horizon_rate_from_annual(r_annual: float, horizon_days: int) -> float:
    """Convert an annual voluntary turnover rate to the exact horizon probability."""
    r = float(r_annual)
    if not math.isfinite(r) or r < 0.0 or r > 1.0:
        raise ValueError(f"r_annual must be in [0.0, 1.0], got {r_annual!r}")
    if horizon_days < 0:
        raise ValueError(f"horizon_days must be non-negative, got {horizon_days!r}")
    if horizon_days == 0 or r == 0.0:
        return 0.0
    if r == 1.0:
        return 1.0
    return 1.0 - (1.0 - r) ** (horizon_days / 365.0)


def solve_bisection_intercept(
    linear_terms: Sequence[float],
    target_mean_prob: float,
    *,
    tol: float = 1e-9,
    max_iter: int = 200,
) -> float:
    """Solve intercept a by bisection so mean(sigmoid(a + linear_terms)) == target_mean_prob."""
    if not linear_terms:
        raise ValueError("linear_terms must not be empty")
    target = float(target_mean_prob)
    if not math.isfinite(target) or target <= 0.0 or target >= 1.0:
        raise ValueError("target_mean_prob must be strictly between 0 and 1")
    if tol <= 0.0:
        raise ValueError("tol must be positive")
    if max_iter <= 0:
        raise ValueError("max_iter must be positive")

    terms = [float(t) for t in linear_terms]
    n = len(terms)

    def mean_prob(a: float) -> float:
        return sum(_sigmoid(a + t) for t in terms) / n

    center = math.log(target / (1.0 - target)) - (sum(terms) / n)
    span = 10.0
    lo = center - span
    hi = center + span
    for _ in range(60):
        if mean_prob(lo) <= target <= mean_prob(hi):
            break
        span *= 2.0
        lo = center - span
        hi = center + span
    else:
        raise ValueError("Failed to bracket bisection root")

    mid = 0.5 * (lo + hi)
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        err = mean_prob(mid) - target
        if abs(err) <= tol or (hi - lo) * 0.5 <= 1e-14:
            return mid
        if err < 0.0:
            lo = mid
        else:
            hi = mid
    return mid


def predict_calibrated_probabilities(
    scores: Sequence[float],
    slope: float,
    intercept: float,
) -> list[float]:
    """Compute calibrated probabilities sigmoid(intercept + slope * score)."""
    b = float(slope)
    a = float(intercept)
    return [_sigmoid(a + b * float(s)) for s in scores]


def format_prob_bucket(prob: float, width_pp: int = 5) -> str:
    """Format a probability as a rounded percentage-point bucket (e.g. '10-15%')."""
    p = float(prob)
    if not math.isfinite(p):
        raise ValueError(f"prob must be finite, got {prob!r}")
    if width_pp <= 0 or width_pp > 100:
        raise ValueError(f"width_pp must be in 1..100, got {width_pp!r}")

    pct = min(100.0, max(0.0, round(p * 100.0, 9)))
    max_lo = max(0, 100 - width_pp)
    lo = min(max_lo, int(pct // width_pp) * width_pp)
    hi = min(100, lo + width_pp)
    return f"{lo}-{hi}%"


def assign_risk_bands(
    scores: Sequence[float],
    *,
    high_share: float = 0.10,
    medium_share: float = 0.20,
) -> BandAssignment:
    """Assign High/Medium/Low risk bands using the exact D30 lower-tie rule."""
    if high_share < 0.0 or medium_share < 0.0 or (high_share + medium_share) > 1.0:
        raise ValueError("Invalid band share configuration")

    n = len(scores)
    if n == 0:
        return BandAssignment(
            bands=(),
            high_threshold=None,
            medium_threshold=None,
            ties_placed_lower_high=0,
            ties_placed_lower_medium=0,
            top_tie_banner=False,
            counts={"High": 0, "Medium": 0, "Low": 0},
        )

    fscores = [float(s) for s in scores]
    if any(not math.isfinite(s) for s in fscores):
        raise ValueError("All scores must be finite")

    score_counts: dict[float, int] = {}
    for s in fscores:
        score_counts[s] = score_counts.get(s, 0) + 1
    distinct_desc = sorted(score_counts.keys(), reverse=True)

    cap_high = math.floor(high_share * n + 1e-12)
    cap_hm = math.floor((high_share + medium_share) * n + 1e-12)

    top_score = distinct_desc[0]
    top_count = score_counts[top_score]

    if top_count > cap_high:
        top_tie_banner = True
        high_threshold = top_score
        n_high = top_count
        ties_placed_lower_high = 0
    else:
        top_tie_banner = False
        cum = 0
        high_threshold = top_score
        ties_placed_lower_high = 0
        for s in distinct_desc:
            cnt = score_counts[s]
            if cum + cnt <= cap_high:
                cum += cnt
                high_threshold = s
            else:
                if cum < cap_high:
                    ties_placed_lower_high = cnt
                break
        n_high = cum

    medium_threshold: float | None = None
    ties_placed_lower_medium = 0
    if n_high < cap_hm:
        cum = n_high
        for s in distinct_desc:
            if s >= high_threshold:
                continue
            cnt = score_counts[s]
            if cum + cnt <= cap_hm:
                cum += cnt
                medium_threshold = s
            else:
                if cum < cap_hm:
                    ties_placed_lower_medium = cnt
                break

    bands: list[str] = []
    counts = {"High": 0, "Medium": 0, "Low": 0}
    for s in fscores:
        if s >= high_threshold:
            band = "High"
        elif medium_threshold is not None and s >= medium_threshold:
            band = "Medium"
        else:
            band = "Low"
        bands.append(band)
        counts[band] += 1

    return BandAssignment(
        bands=tuple(bands),
        high_threshold=high_threshold,
        medium_threshold=medium_threshold,
        ties_placed_lower_high=ties_placed_lower_high,
        ties_placed_lower_medium=ties_placed_lower_medium,
        top_tie_banner=top_tie_banner,
        counts=counts,
    )


# ---------------------------------------------------------------------------
# Production gate verification and scoring layer (Step 10)
# ---------------------------------------------------------------------------

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_VALID_FAMILIES: frozenset[str] = frozenset({"M0", "M1", "M2", "M3"})
_VALID_HORIZONS: frozenset[int] = frozenset({90, 180})
_SIGNAL_REGISTRY_INDEX: dict[str, tuple[int, str]] = {
    spec.id: (idx, spec.kind) for idx, spec in enumerate(SIGNAL_REGISTRY)
}


class ModelVerificationError(ValueError):
    """Raised when frozen model or holdout-result verification fails closed."""


class ModelDevModeRequiredError(RuntimeError):
    """Raised when holdout-result.json is missing and dev_mode is not enabled."""


@dataclass(frozen=True)
class ModelGateState:
    """Verified release-gate state governing full, fallback, or dev execution mode."""

    mode: str  # "full" | "fallback" | "dev"
    model_spec: dict[str, Any] | None
    model_sha256: str
    model_version: str
    horizon_days: int
    holdout_status: str  # "passed" | "failed" | "unvalidated"
    survey_variant_active: bool
    not_validated_banner: bool
    active_spec: dict[str, Any] | None
    notices: tuple[str, ...] = ()


@dataclass
class ProductionScoreResult:
    """Production scoring output for HR-only payload and downstream aggregation."""

    employee_records: list[dict[str, Any]]
    band_assignment: BandAssignment
    horizon_days: int
    annual_rate: float
    horizon_target_rate: float
    calibration_slope: float
    calibration_intercept: float
    m0_diagnostics: dict[str, Any] | None
    model_version: str
    model_family: str
    survey_variant_active: bool
    not_validated_banner: bool


def _validate_spec_payload(
    spec: Any,
    *,
    label: str,
    inherited_version: str | None = None,
    inherited_horizon: int | None = None,
) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ModelVerificationError(f"{label} must be a JSON object")

    family = spec.get("family")
    if family not in _VALID_FAMILIES:
        raise ModelVerificationError(f"{label}.family invalid: {family!r}")

    horizon = spec.get("horizon_days", inherited_horizon)
    if isinstance(horizon, bool) or horizon not in _VALID_HORIZONS:
        raise ModelVerificationError(f"{label}.horizon_days invalid: {horizon!r}")
    if inherited_horizon is not None and horizon != inherited_horizon:
        raise ModelVerificationError(
            f"{label}.horizon_days ({horizon}) must match default horizon ({inherited_horizon})"
        )

    na_strategy = spec.get("na_strategy")
    if na_strategy not in _VALID_NA_STRATEGIES:
        raise ModelVerificationError(f"{label}.na_strategy invalid: {na_strategy!r}")

    slope_raw = spec.get("calibration_slope")
    if isinstance(slope_raw, bool) or not isinstance(slope_raw, (int, float)):
        raise ModelVerificationError(f"{label}.calibration_slope must be numeric")
    slope = float(slope_raw)
    if not math.isfinite(slope):
        raise ModelVerificationError(f"{label}.calibration_slope must be finite")

    features = spec.get("features")
    if not isinstance(features, dict):
        raise ModelVerificationError(f"{label}.features must be a JSON object")

    ids = features.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(x, str) and x.strip() for x in ids):
        raise ModelVerificationError(f"{label}.features.ids must be a non-empty list of strings")

    weights = features.get("weights")
    if weights is not None and not isinstance(weights, dict):
        raise ModelVerificationError(f"{label}.features.weights must be a dict")
    research_weights = features.get("research_weights")
    if research_weights is not None and not isinstance(research_weights, dict):
        raise ModelVerificationError(f"{label}.features.research_weights must be a dict")
    if not weights and not research_weights:
        raise ModelVerificationError(f"{label}.features must define weights or research_weights")

    normalized = copy.deepcopy(spec)
    normalized["horizon_days"] = int(horizon)
    normalized["calibration_slope"] = slope
    if "version" not in normalized and inherited_version is not None:
        normalized["version"] = inherited_version
    return normalized


def load_and_verify_model_gate(
    model_path: str | Path,
    result_path: str | Path | None = None,
    *,
    dev_mode: bool = False,
    survey_identified: bool = False,
) -> ModelGateState:
    """Load and SHA-256-verify scorecard-v1-frozen.json and holdout-result.json."""
    m_path = Path(model_path)
    if not m_path.is_file():
        raise ModelVerificationError(f"Missing frozen model file: {m_path}")

    try:
        raw_model = json.loads(m_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelVerificationError(f"Failed to read frozen model JSON {m_path}: {exc}") from exc

    if not isinstance(raw_model, dict):
        raise ModelVerificationError("Frozen model JSON must be an object")

    for req_key in (
        "version",
        "family",
        "horizon_days",
        "features",
        "na_strategy",
        "calibration_slope",
        "sha256",
    ):
        if req_key not in raw_model:
            raise ModelVerificationError(f"Frozen model missing required field: {req_key}")

    version = raw_model.get("version")
    if not isinstance(version, str) or not version.strip():
        raise ModelVerificationError("Frozen model version must be a non-empty string")

    declared_sha = raw_model.get("sha256")
    if not isinstance(declared_sha, str) or not _SHA256_HEX_RE.match(declared_sha):
        raise ModelVerificationError(f"Frozen model sha256 malformed: {declared_sha!r}")

    payload_without_sha = {k: v for k, v in raw_model.items() if k != "sha256"}
    computed_sha = canonical_sha256(payload_without_sha)
    if computed_sha != declared_sha:
        raise ModelVerificationError(
            f"Frozen model SHA-256 mismatch: expected {declared_sha}, computed {computed_sha}"
        )

    validated_model = _validate_spec_payload(raw_model, label="frozen_model")
    raw_sv = raw_model.get("survey_variant")
    if raw_sv is not None:
        validated_model["survey_variant"] = _validate_spec_payload(
            raw_sv,
            label="frozen_model.survey_variant",
            inherited_version=version,
            inherited_horizon=validated_model["horizon_days"],
        )
    else:
        validated_model["survey_variant"] = None

    horizon_days = int(validated_model["horizon_days"])
    default_spec = {k: v for k, v in copy.deepcopy(validated_model).items() if k != "survey_variant"}
    notices: list[str] = []

    if result_path is None or not Path(result_path).exists():
        if not dev_mode:
            raise ModelDevModeRequiredError(
                "Holdout result file is absent; --dev mode is required to run an unvalidated model."
            )
        notices.append("DEV MODE: holdout-result.json missing; model is NOT validated.")
        if survey_identified:
            notices.append(
                "Survey variant requires a recorded holdout result (D18); using default model in dev mode."
            )
        return ModelGateState(
            mode="dev",
            model_spec=validated_model,
            model_sha256=declared_sha,
            model_version=version,
            horizon_days=horizon_days,
            holdout_status="unvalidated",
            survey_variant_active=False,
            not_validated_banner=True,
            active_spec=default_spec,
            notices=tuple(notices),
        )

    r_path = Path(result_path)
    if not r_path.is_file():
        raise ModelVerificationError(f"Holdout result path is not a file: {r_path}")

    try:
        raw_result = json.loads(r_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelVerificationError(f"Failed to read holdout result JSON {r_path}: {exc}") from exc

    if not isinstance(raw_result, dict):
        raise ModelVerificationError("Holdout result JSON must be an object")

    res_sha = raw_result.get("model_sha256")
    if res_sha != declared_sha:
        raise ModelVerificationError(
            f"Holdout result model_sha256 mismatch: expected {declared_sha}, got {res_sha!r}"
        )

    status = raw_result.get("status")
    if status not in ("passed", "failed"):
        raise ModelVerificationError(f"Invalid holdout result status: {status!r}")

    halt_release = bool(raw_result.get("halt_release", False))
    if status == "failed" or halt_release:
        if status == "failed":
            notices.append("Holdout verdict is 'failed'; entering fallback mode (FR-31).")
        if halt_release:
            notices.append("Holdout halt_release=True; entering fallback mode (FR-31).")
        return ModelGateState(
            mode="fallback",
            model_spec=validated_model,
            model_sha256=declared_sha,
            model_version=version,
            horizon_days=horizon_days,
            holdout_status=str(status),
            survey_variant_active=False,
            not_validated_banner=False,
            active_spec=None,
            notices=tuple(notices),
        )

    # status == "passed" and not halt_release -> full mode
    frozen_sv = validated_model.get("survey_variant")
    result_sv = raw_result.get("survey_variant")
    if (
        survey_identified
        and frozen_sv is not None
        and isinstance(result_sv, Mapping)
        and result_sv.get("variant_status") == "passed"
    ):
        active_spec = copy.deepcopy(frozen_sv)
        survey_variant_active = True
        notices.append("Survey identified (D3) and survey_variant passed holdout (D18); survey model active.")
    else:
        active_spec = default_spec
        survey_variant_active = False
        if not survey_identified:
            notices.append("Survey not identified (D3); using default model without individual survey answers.")
        elif frozen_sv is None:
            notices.append("Frozen model has no survey_variant; using default model.")
        elif not isinstance(result_sv, Mapping) or not result_sv.get("variant_status"):
            notices.append("Holdout result has no recorded survey_variant status (D18); using default model.")
        else:
            notices.append(
                f"survey_variant variant_status={result_sv.get('variant_status')!r}; using default model (D18/D20)."
            )

    return ModelGateState(
        mode="full",
        model_spec=validated_model,
        model_sha256=declared_sha,
        model_version=version,
        horizon_days=horizon_days,
        holdout_status="passed",
        survey_variant_active=survey_variant_active,
        not_validated_banner=False,
        active_spec=active_spec,
        notices=tuple(notices),
    )


def _filter_feature_map(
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


def _compute_linear_contributions(
    row: Mapping[str, float | None],
    weights: Mapping[str, float],
    feature_ids: Sequence[str],
    *,
    na_strategy: str,
    max_weights: Mapping[str, float] | None,
    feature_means: Mapping[str, float] | None,
    feature_stds: Mapping[str, float] | None,
) -> dict[str, float]:
    """Compute per-feature positive/negative contributions for non-missing entries."""
    w_resolved = _resolve_weights(weights, feature_ids)
    mw_resolved = _resolve_weights(max_weights, feature_ids) if max_weights is not None else None
    means = feature_means or {}
    stds = feature_stds or {}

    if na_strategy == "applicable_normalized":
        denom = 0.0
        denom_map = mw_resolved if mw_resolved is not None else w_resolved
        for fid in feature_ids:
            if fid not in w_resolved:
                continue
            val = row.get(fid)
            if val is not None and math.isfinite(float(val)):
                if mw_resolved is not None:
                    denom += float(denom_map.get(fid, 0.0))
                else:
                    denom += abs(float(w_resolved[fid]))
        if denom <= 0.0:
            return {}
        return {
            fid: (w_resolved[fid] * float(row[fid])) / denom
            for fid in feature_ids
            if fid in w_resolved and row.get(fid) is not None and math.isfinite(float(row[fid]))
        }

    if na_strategy in ("unscaled", "neutral_imputation"):
        return {
            fid: w_resolved[fid] * float(row[fid])
            for fid in feature_ids
            if fid in w_resolved and row.get(fid) is not None and math.isfinite(float(row[fid]))
        }

    if na_strategy == "standardized_neutral":
        out: dict[str, float] = {}
        for fid in feature_ids:
            if fid not in w_resolved:
                continue
            val = row.get(fid)
            if val is None or not math.isfinite(float(val)):
                continue
            m = float(means.get(fid, 0.0))
            sd = float(stds.get(fid, 1.0)) if feature_stds is not None else 1.0
            z = (float(val) - m) / sd if sd > 0.0 else 0.0
            out[fid] = w_resolved[fid] * z
        return out

    raise ValueError(f"Unsupported na_strategy: {na_strategy!r}")


def _score_active_spec(
    feature_rows: Sequence[dict[str, float | None]],
    spec: Mapping[str, Any],
) -> tuple[list[float], list[dict[str, float]], dict[str, Any] | None]:
    family = str(spec["family"])
    na_strategy = str(spec["na_strategy"])
    features_cfg: Mapping[str, Any] = spec["features"]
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
        rw = _filter_feature_map(rw_raw, feature_ids)
        m0_cfg = features_cfg.get("m0_config") or {}
        m0_state = fit_m0_weights(
            directed_rows,
            feature_ids,
            rw,
            max_iter=int(m0_cfg.get("power_iter_max_steps", m0_cfg.get("max_iter", M0_DEFAULT_MAX_ITER))),
            tol=float(m0_cfg.get("power_iter_tol", m0_cfg.get("tol", M0_DEFAULT_TOL))),
            min_positive=int(m0_cfg.get("min_positive_loadings", m0_cfg.get("min_positive", M0_MIN_POSITIVE_LOADINGS))),
        )
        scores = score_m0(directed_rows, m0_state)
        weights_m0 = m0_state["weights"]
        means_m0 = m0_state["feature_means"]
        stds_m0 = m0_state["feature_stds"]
        zero_var = set(m0_state.get("zero_variance_features") or ())
        score_sd = float(m0_state.get("score_sd", 0.0))

        contribs: list[dict[str, float]] = []
        for d_row in directed_rows:
            c_map: dict[str, float] = {}
            if score_sd > 1e-12:
                for fid in feature_ids:
                    if fid in zero_var:
                        continue
                    sd = float(stds_m0.get(fid, 0.0))
                    val = d_row.get(fid)
                    if sd <= 1e-12 or val is None or not math.isfinite(float(val)):
                        continue
                    z = (float(val) - float(means_m0.get(fid, 0.0))) / sd
                    c_map[fid] = (float(weights_m0.get(fid, 0.0)) * z) / score_sd
            contribs.append(c_map)

        m0_diag = {
            "weights": dict(m0_state["weights"]),
            "var_explained_pct": m0_state["var_explained_pct"],
            "fallback_used": m0_state["fallback_used"],
            "zero_variance_features": list(m0_state["zero_variance_features"]),
            "clamped_features": list(m0_state["clamped_features"]),
            "max_feature_energy_share": m0_state["max_feature_energy_share"],
            "active_loadings_gt_0_10": m0_state["active_loadings_gt_0_10"],
        }
        return scores, contribs, m0_diag

    std_cfg = features_cfg.get("standardization") or {}
    raw_means = std_cfg.get("feature_means") or std_cfg.get("means")
    raw_stds = std_cfg.get("feature_stds") or std_cfg.get("stds")
    feature_means = _filter_feature_map(raw_means, feature_ids) if raw_means else None
    feature_stds = _filter_feature_map(raw_stds, feature_ids) if raw_stds else None
    max_weights_raw = features_cfg.get("max_weights")
    max_weights = _filter_feature_map(max_weights_raw, feature_ids) if max_weights_raw else None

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
        contribs = [{} for _ in range(len(feature_rows))]
        for group_name, group_fids in m2_groups.items():
            g_weight = float(raw_weights.get(group_name, 0.0))
            if g_weight == 0.0:
                continue
            g_fids = [str(f) for f in group_fids if str(f) in feature_ids]
            g_rows = [{fid: r.get(fid) for fid in g_fids} for r in feature_rows]
            g_rw = _filter_feature_map(rw_all, g_fids)
            g_mw = _filter_feature_map(max_weights_raw, g_fids) if max_weights_raw else None
            g_means = _filter_feature_map(raw_means, g_fids) if raw_means else None
            g_stds = _filter_feature_map(raw_stds, g_fids) if raw_stds else None
            g_scores = score_linear_model(
                g_rows,
                g_rw,
                na_strategy=na_strategy,
                max_weights=g_mw,
                feature_means=g_means,
                feature_stds=g_stds,
            )
            for idx, (gs, g_row) in enumerate(zip(g_scores, g_rows)):
                combined[idx] += g_weight * gs
                g_contribs = _compute_linear_contributions(
                    g_row,
                    g_rw,
                    g_fids,
                    na_strategy=na_strategy,
                    max_weights=g_mw,
                    feature_means=g_means,
                    feature_stds=g_stds,
                )
                for fid, cval in g_contribs.items():
                    contribs[idx][fid] = contribs[idx].get(fid, 0.0) + g_weight * cval
        return combined, contribs, None

    if not raw_weights:
        raw_weights = dict(features_cfg.get("research_weights") or {})
    weights = _filter_feature_map(raw_weights, feature_ids)
    filtered_rows = [{fid: r.get(fid) for fid in feature_ids} for r in feature_rows]
    scores = score_linear_model(
        filtered_rows,
        weights,
        na_strategy=na_strategy,
        max_weights=max_weights,
        feature_means=feature_means,
        feature_stds=feature_stds,
    )
    contribs = [
        _compute_linear_contributions(
            f_row,
            weights,
            feature_ids,
            na_strategy=na_strategy,
            max_weights=max_weights,
            feature_means=feature_means,
            feature_stds=feature_stds,
        )
        for f_row in filtered_rows
    ]
    return scores, contribs, None


def _select_top_drivers(
    eid: str,
    contrib_map: Mapping[str, float],
    feature_row: Mapping[str, float | None],
    emp_details: Mapping[str, Mapping[str, Any]],
    *,
    top_n: int = 3,
) -> list[dict[str, Any]]:
    candidates: list[tuple[float, int, str, str, Any, Any]] = []
    for fid, contrib in contrib_map.items():
        if not math.isfinite(contrib) or contrib <= 0.0:
            continue
        raw_val = feature_row.get(fid)
        if raw_val is None or not math.isfinite(float(raw_val)):
            continue
        det = emp_details.get(fid) or {}
        if det.get("eligible") is False or det.get("fired") is False:
            continue
        reg_idx, kind = _SIGNAL_REGISTRY_INDEX.get(fid, (999, "context"))
        actual_val = det.get("actual_value", raw_val)
        event_date = det.get("event_date")
        candidates.append((float(contrib), reg_idx, fid, kind, actual_val, event_date))

    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [
        {
            "signal_id": fid,
            "kind": kind,
            "contribution": contrib,
            "actual_value": actual_val,
            "event_date": event_date,
            "action_id": fid,
        }
        for contrib, _, fid, kind, actual_val, event_date in candidates[:top_n]
    ]


def score_production_cohort(
    feature_result: FeatureResult,
    gate_state: ModelGateState,
    *,
    annual_rate: float,
    identifiers_by_id: Mapping[str, str],
    active_tables: Mapping[str, list[dict[str, Any]]],
) -> ProductionScoreResult:
    """Score an active unlabeled cohort using the verified model gate."""
    if gate_state.mode == "fallback" or gate_state.active_spec is None:
        raise RuntimeError("Model scoring is forbidden in fallback mode (FR-31).")

    employee_ids = list(feature_result.employee_ids)
    if not employee_ids:
        raise ValueError("Cannot score an empty cohort.")

    r_ann = float(annual_rate)
    if not math.isfinite(r_ann) or r_ann <= 0.0 or r_ann >= 1.0:
        raise ValueError(f"annual_rate must be strictly between 0 and 1, got {annual_rate!r}")

    spec = gate_state.active_spec
    horizon_days = int(spec.get("horizon_days", gate_state.horizon_days))
    slope = float(spec["calibration_slope"])
    family = str(spec["family"])
    model_version = str(spec.get("version") or gate_state.model_version)

    emp_meta_by_id: dict[str, Mapping[str, Any]] = {}
    for row in active_tables.get("employees_current") or []:
        eid = str(row.get("employee_id") or "").strip()
        if eid and eid not in emp_meta_by_id:
            emp_meta_by_id[eid] = row

    feature_rows = [feature_result.rows[eid] for eid in employee_ids]
    scores, per_emp_contribs, m0_diag = _score_active_spec(feature_rows, spec)

    pi_horizon = horizon_rate_from_annual(r_ann, horizon_days)
    linear_terms = [slope * s for s in scores]
    intercept = solve_bisection_intercept(linear_terms, pi_horizon, tol=1e-9)
    probs = predict_calibrated_probabilities(scores, slope, intercept)
    band_assignment = assign_risk_bands(scores)

    employee_records: list[dict[str, Any]] = []
    for idx, eid in enumerate(employee_ids):
        meta = emp_meta_by_id.get(eid, {})
        drivers = _select_top_drivers(
            eid,
            per_emp_contribs[idx],
            feature_result.rows[eid],
            feature_result.details.get(eid) or {},
            top_n=3,
        )
        prob_val = probs[idx]
        employee_records.append(
            {
                "employee_id": eid,
                "name": str(identifiers_by_id.get(eid, "")),
                "division_name": str(meta.get("division_name") or ""),
                "org_unit_name": str(meta.get("org_unit_name") or ""),
                "band": band_assignment.bands[idx],
                "prob": prob_val,
                "prob_bucket": format_prob_bucket(prob_val),
                "score": scores[idx],
                "drivers": drivers,
                "signal_coverage": copy.deepcopy(feature_result.signal_coverage.get(eid, {})),
            }
        )

    return ProductionScoreResult(
        employee_records=employee_records,
        band_assignment=band_assignment,
        horizon_days=horizon_days,
        annual_rate=r_ann,
        horizon_target_rate=pi_horizon,
        calibration_slope=slope,
        calibration_intercept=intercept,
        m0_diagnostics=m0_diag,
        model_version=model_version,
        model_family=family,
        survey_variant_active=gate_state.survey_variant_active,
        not_validated_banner=gate_state.not_validated_banner,
    )
