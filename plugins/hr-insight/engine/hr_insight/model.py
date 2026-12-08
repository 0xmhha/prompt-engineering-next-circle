"""Pure-stdlib core scoring, M0 PCA power iteration, calibration, and D30 banding math."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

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
