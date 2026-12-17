"""Pure Python 3.11+ standard-library statistics for HR Insight research & holdout."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import statistics
from pathlib import Path
from typing import Any, Sequence

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_binary_y(y_true: Sequence[int], name: str = "y_true") -> list[int]:
    if not y_true:
        raise ValueError(f"{name} must not be empty")
    out: list[int] = []
    for i, val in enumerate(y_true):
        if isinstance(val, bool) or val not in (0, 1):
            if val in (0, 1) and isinstance(val, bool):
                out.append(int(val))
            else:
                raise ValueError(f"{name}[{i}] must be 0 or 1, got {val!r}")
        else:
            out.append(int(val))
    return out


def _midranks(values: Sequence[float]) -> list[float]:
    n = len(values)
    order = sorted(range(n), key=lambda idx: values[idx])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        val = values[order[i]]
        while j < n and values[order[j]] == val:
            j += 1
        # Average of 1-based ranks (i+1) .. j is 0.5 * ((i + 1) + j)
        avg_rank = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            ranks[order[k]] = avg_rank
        i = j
    return ranks


def delong_auc_ci(
    y_true: Sequence[int],
    y_score: Sequence[float],
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Compute ROC-AUC and tie-aware DeLong (1988) confidence interval.

    Uses mid-rank placement values V10 and V01 so integer/tied scores match
    exact DeLong structural components in O(N log N) time.
    """
    if len(y_true) != len(y_score):
        raise ValueError("y_true and y_score must have equal length")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be strictly between 0 and 1")

    y_bin = _validate_binary_y(y_true)
    pos_scores: list[float] = []
    neg_scores: list[float] = []
    for y_val, s_raw in zip(y_bin, y_score):
        s_val = float(s_raw)
        if not math.isfinite(s_val):
            raise ValueError(f"y_score contains non-finite value: {s_raw!r}")
        if y_val == 1:
            pos_scores.append(s_val)
        else:
            neg_scores.append(s_val)

    m = len(pos_scores)
    n = len(neg_scores)
    if m == 0 or n == 0:
        raise ValueError("delong_auc_ci requires at least one positive and one negative sample")

    combined = pos_scores + neg_scores
    tz = _midranks(combined)
    tx = _midranks(pos_scores)
    ty = _midranks(neg_scores)

    v10 = [(tz[i] - tx[i]) / n for i in range(m)]
    v01 = [1.0 - (tz[m + j] - ty[j]) / m for j in range(n)]

    auc = sum(v10) / m
    s10_sq = sum((v - auc) ** 2 for v in v10) / (m - 1) if m > 1 else 0.0
    s01_sq = sum((v - auc) ** 2 for v in v01) / (n - 1) if n > 1 else 0.0
    var = max(0.0, s10_sq / m + s01_sq / n)
    se = math.sqrt(var)

    z = statistics.NormalDist().inv_cdf(1.0 - alpha / 2.0)
    ci_low = max(0.0, auc - z * se)
    ci_high = min(1.0, auc + z * se)

    return {
        "auc": auc,
        "se": se,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "n_pos": m,
        "n_neg": n,
    }


def brier_score(y_true: Sequence[int], y_prob: Sequence[float]) -> float:
    """Compute Brier score mean((p_i - y_i)^2)."""
    if len(y_true) != len(y_prob):
        raise ValueError("y_true and y_prob must have equal length")
    y_bin = _validate_binary_y(y_true)
    total = 0.0
    for y_val, p_raw in zip(y_bin, y_prob):
        p_val = float(p_raw)
        if not math.isfinite(p_val):
            raise ValueError(f"y_prob contains non-finite value: {p_raw!r}")
        total += (p_val - y_val) ** 2
    return total / len(y_bin)


def brier_skill_score(y_true: Sequence[int], y_prob: Sequence[float]) -> float:
    """Compute Brier Skill Score relative to base-rate climatology: 1 - BS / BS_ref."""
    y_bin = _validate_binary_y(y_true)
    bs = brier_score(y_bin, y_prob)
    p_bar = sum(y_bin) / len(y_bin)
    bs_ref = p_bar * (1.0 - p_bar)
    if bs_ref <= 0.0:
        return 0.0
    return 1.0 - (bs / bs_ref)


def wilson_ci(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Compute Wilson score confidence interval (ci_low, ci_high) for a binomial rate."""
    if n <= 0:
        raise ValueError("n must be positive")
    if successes < 0 or successes > n:
        raise ValueError("successes must be in [0, n]")
    if z <= 0.0:
        raise ValueError("z must be positive")

    p_hat = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p_hat + z2 / (2.0 * n)) / denom
    half = z * math.sqrt((p_hat * (1.0 - p_hat)) / n + z2 / (4.0 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _sigmoid(eta: float) -> float:
    if eta >= 0.0:
        return 1.0 / (1.0 + math.exp(-eta))
    exp_eta = math.exp(eta)
    return exp_eta / (1.0 + exp_eta)


def _softplus(eta: float) -> float:
    if eta >= 0.0:
        return eta + math.log1p(math.exp(-eta))
    return math.log1p(math.exp(eta))


def _solve_linear_system(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve linear system A x = b via Gaussian elimination with partial pivoting."""
    m = len(a)
    if m == 0:
        return []
    aug = [row[:] + [b[i]] for i, row in enumerate(a)]

    for col in range(m):
        pivot_row = max(range(col, m), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot_row][col]) < 1e-14:
            raise ValueError("Singular matrix in linear solver")
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]

        pivot = aug[col][col]
        for j in range(col, m + 1):
            aug[col][j] /= pivot
        for r in range(m):
            if r == col:
                continue
            factor = aug[r][col]
            if factor == 0.0:
                continue
            for j in range(col, m + 1):
                aug[r][j] -= factor * aug[col][j]

    return [aug[i][m] for i in range(m)]


def _invert_matrix(a: list[list[float]]) -> list[list[float]]:
    """Invert square matrix via Gauss-Jordan elimination with partial pivoting."""
    m = len(a)
    if m == 0:
        return []
    aug = [
        row[:] + [1.0 if i == j else 0.0 for j in range(m)]
        for i, row in enumerate(a)
    ]

    for col in range(m):
        pivot_row = max(range(col, m), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot_row][col]) < 1e-14:
            raise ValueError("Singular matrix in matrix inversion")
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]

        pivot = aug[col][col]
        for j in range(2 * m):
            aug[col][j] /= pivot
        for r in range(m):
            if r == col:
                continue
            factor = aug[r][col]
            if factor == 0.0:
                continue
            for j in range(2 * m):
                aug[r][j] -= factor * aug[col][j]

    return [row[m:] for row in aug]


def _solve_damped(a: list[list[float]], rhs: list[float]) -> list[float]:
    for eps in (0.0, 1e-12, 1e-9, 1e-6, 1e-4):
        try:
            mat = [
                [val + (eps if i == j else 0.0) for j, val in enumerate(row)]
                for i, row in enumerate(a)
            ]
            return _solve_linear_system(mat, rhs)
        except ValueError:
            continue
    return [0.0 for _ in rhs]


def _invert_damped(a: list[list[float]]) -> list[list[float]]:
    for eps in (0.0, 1e-12, 1e-9, 1e-6, 1e-4):
        try:
            mat = [
                [val + (eps if i == j else 0.0) for j, val in enumerate(row)]
                for i, row in enumerate(a)
            ]
            return _invert_matrix(mat)
        except ValueError:
            continue
    m = len(a)
    return [[0.0] * m for _ in range(m)]


def _logistic_loss_and_grads(
    X: list[list[float]],
    y: list[int],
    b0: float,
    w: list[float],
    ridge_lambda: float,
    prior: list[float],
    fit_intercept: bool,
) -> tuple[float, list[float], float, list[float], list[float]]:
    p = len(w)
    n_obs = len(X)
    probs = [0.0] * n_obs
    w_diag = [0.0] * n_obs
    nll = 0.0
    g_b0 = 0.0
    g_w = [0.0] * p

    for i in range(n_obs):
        row = X[i]
        eta = b0 + sum(row[j] * w[j] for j in range(p))
        prob = _sigmoid(eta)
        probs[i] = prob
        w_diag[i] = prob * (1.0 - prob)
        nll += _softplus(eta) - y[i] * eta
        diff = prob - y[i]
        if fit_intercept:
            g_b0 += diff
        for j in range(p):
            g_w[j] += row[j] * diff

    reg = 0.0
    if ridge_lambda > 0.0:
        for j in range(p):
            delta_prior = w[j] - prior[j]
            reg += 0.5 * ridge_lambda * (delta_prior * delta_prior)
            g_w[j] += ridge_lambda * delta_prior

    return nll + reg, probs, g_b0, g_w, w_diag


def _build_hessian_subset(
    X: list[list[float]],
    w_diag: list[float],
    active_w_indices: list[int],
    ridge_lambda: float,
    include_intercept: bool,
) -> list[list[float]]:
    offset = 1 if include_intercept else 0
    m = offset + len(active_w_indices)
    h = [[0.0] * m for _ in range(m)]

    for i, row in enumerate(X):
        wi = w_diag[i]
        if include_intercept:
            h[0][0] += wi
            for k, col in enumerate(active_w_indices):
                val = wi * row[col]
                h[0][offset + k] += val
                h[offset + k][0] += val
        for r_idx, c1 in enumerate(active_w_indices):
            w_r = wi * row[c1]
            for c_idx in range(r_idx, len(active_w_indices)):
                c2 = active_w_indices[c_idx]
                add = w_r * row[c2]
                h[offset + r_idx][offset + c_idx] += add
                if r_idx != c_idx:
                    h[offset + c_idx][offset + r_idx] += add

    if ridge_lambda > 0.0:
        for k in range(len(active_w_indices)):
            h[offset + k][offset + k] += ridge_lambda

    return h


def fit_logistic_newton(
    X: Sequence[Sequence[float]],
    y: Sequence[int],
    ridge_lambda: float = 0.0,
    prior_weights: Sequence[float] | None = None,
    fit_intercept: bool = True,
    non_negative: bool = False,
    max_iter: int = 100,
    tol: float = 1e-9,
) -> dict[str, Any]:
    """Fit logistic regression via exact Newton-Raphson with backtracking line search.

    Minimizes:
        NLL(b0, w) + 0.5 * ridge_lambda * ||w - prior_weights||_2^2
    with optional non-negativity constraint w >= 0 via KKT active-set Newton.

    Returns dict with keys:
        intercept, weights, converged, iterations, df_eff, se_weights.
    """
    y_bin = _validate_binary_y(y, name="y")
    n_obs = len(X)
    if n_obs != len(y_bin):
        raise ValueError("X and y must have equal number of rows")
    if n_obs == 0:
        raise ValueError("X must not be empty")
    p = len(X[0])
    if p == 0:
        raise ValueError("X must have at least one feature column")
    if ridge_lambda < 0.0:
        raise ValueError("ridge_lambda must be non-negative")

    x_mat = [[float(v) for v in row] for row in X]
    for idx, row in enumerate(x_mat):
        if len(row) != p:
            raise ValueError(f"X[{idx}] has {len(row)} columns, expected {p}")

    if prior_weights is None:
        prior = [0.0] * p
    else:
        if len(prior_weights) != p:
            raise ValueError("prior_weights length must match number of features")
        prior = [float(v) for v in prior_weights]

    y_sum = sum(y_bin)
    b0 = math.log((y_sum + 0.5) / (n_obs - y_sum + 0.5)) if fit_intercept else 0.0
    w = [0.0] * p

    converged = False
    iterations = 0
    all_w_indices = list(range(p))

    for it in range(1, max_iter + 1):
        iterations = it
        loss, _, g_b0, g_w, w_diag = _logistic_loss_and_grads(
            x_mat, y_bin, b0, w, ridge_lambda, prior, fit_intercept
        )

        if not non_negative:
            g_full = ([g_b0] if fit_intercept else []) + g_w
            if max(abs(val) for val in g_full) <= tol:
                converged = True
                break

            h_full = _build_hessian_subset(
                x_mat, w_diag, all_w_indices, ridge_lambda, fit_intercept
            )
            rhs = [-val for val in g_full]
            delta = _solve_damped(h_full, rhs)
            slope = sum(gi * di for gi, di in zip(g_full, delta))
            if slope >= 0.0:
                delta = [-gi for gi in g_full]
                slope = -sum(gi * gi for gi in g_full)

            offset = 1 if fit_intercept else 0
            alpha = 1.0
            accepted = False
            while alpha >= 1e-12:
                b0_try = b0 + (alpha * delta[0] if fit_intercept else 0.0)
                w_try = [w[j] + alpha * delta[offset + j] for j in range(p)]
                loss_try, _, _, _, _ = _logistic_loss_and_grads(
                    x_mat, y_bin, b0_try, w_try, ridge_lambda, prior, fit_intercept
                )
                if loss_try <= loss + 1e-4 * alpha * slope:
                    b0 = b0_try
                    w = w_try
                    accepted = True
                    break
                alpha *= 0.5

            if not accepted:
                break
            if max(abs(alpha * di) for di in delta) <= tol * 1e-2:
                _, _, g_b0_new, g_w_new, _ = _logistic_loss_and_grads(
                    x_mat, y_bin, b0, w, ridge_lambda, prior, fit_intercept
                )
                g_new = ([g_b0_new] if fit_intercept else []) + g_w_new
                if max(abs(val) for val in g_new) <= tol:
                    converged = True
                    break
        else:
            for j in range(p):
                if w[j] <= 1e-14:
                    w[j] = 0.0

            kkt_ok = (abs(g_b0) <= tol) if fit_intercept else True
            if kkt_ok:
                for j in range(p):
                    if w[j] > 0.0 and abs(g_w[j]) > tol:
                        kkt_ok = False
                        break
                    if w[j] == 0.0 and g_w[j] < -tol:
                        kkt_ok = False
                        break
            if kkt_ok:
                converged = True
                break

            free_w = [j for j in range(p) if not (w[j] == 0.0 and g_w[j] >= -tol)]
            g_sub = ([g_b0] if fit_intercept else []) + [g_w[j] for j in free_w]
            h_sub = _build_hessian_subset(
                x_mat, w_diag, free_w, ridge_lambda, fit_intercept
            )
            delta_sub = _solve_damped(h_sub, [-val for val in g_sub])
            offset = 1 if fit_intercept else 0
            delta_b0 = delta_sub[0] if fit_intercept else 0.0
            delta_w = [0.0] * p
            for k, j in enumerate(free_w):
                delta_w[j] = delta_sub[offset + k]

            if sum(gi * di for gi, di in zip(g_sub, delta_sub)) >= 0.0:
                delta_b0 = -g_b0 if fit_intercept else 0.0
                delta_w = [(-g_w[j] if j in free_w else 0.0) for j in range(p)]

            alpha = 1.0
            accepted = False
            while alpha >= 1e-12:
                b0_try = b0 + alpha * delta_b0
                w_try = [max(0.0, w[j] + alpha * delta_w[j]) for j in range(p)]
                loss_try, _, _, _, _ = _logistic_loss_and_grads(
                    x_mat, y_bin, b0_try, w_try, ridge_lambda, prior, fit_intercept
                )
                proj_slope = (
                    (g_b0 * (b0_try - b0) if fit_intercept else 0.0)
                    + sum(g_w[j] * (w_try[j] - w[j]) for j in range(p))
                )
                if loss_try <= loss + 1e-4 * proj_slope or loss_try < loss - 1e-15:
                    b0 = b0_try
                    w = [0.0 if val <= 1e-14 else val for val in w_try]
                    accepted = True
                    break
                alpha *= 0.5

            if not accepted:
                # Fallback projected steepest descent step
                alpha = 1.0
                while alpha >= 1e-12:
                    b0_try = b0 - (alpha * g_b0 if fit_intercept else 0.0)
                    w_try = [max(0.0, w[j] - alpha * g_w[j]) for j in range(p)]
                    loss_try, _, _, _, _ = _logistic_loss_and_grads(
                        x_mat, y_bin, b0_try, w_try, ridge_lambda, prior, fit_intercept
                    )
                    proj_slope = (
                        (g_b0 * (b0_try - b0) if fit_intercept else 0.0)
                        + sum(g_w[j] * (w_try[j] - w[j]) for j in range(p))
                    )
                    if loss_try <= loss + 1e-4 * proj_slope:
                        b0 = b0_try
                        w = [0.0 if val <= 1e-14 else val for val in w_try]
                        accepted = True
                        break
                    alpha *= 0.5
                if not accepted:
                    break

    # Final evaluation for df_eff and se_weights
    _, _, g_b0_f, g_w_f, w_diag_f = _logistic_loss_and_grads(
        x_mat, y_bin, b0, w, ridge_lambda, prior, fit_intercept
    )
    if not converged:
        if not non_negative:
            g_chk = ([g_b0_f] if fit_intercept else []) + g_w_f
            converged = max(abs(val) for val in g_chk) <= tol * 10.0
        else:
            ok = (abs(g_b0_f) <= tol * 10.0) if fit_intercept else True
            if ok:
                for j in range(p):
                    if (w[j] > 0.0 and abs(g_w_f[j]) > tol * 10.0) or (
                        w[j] == 0.0 and g_w_f[j] < -tol * 10.0
                    ):
                        ok = False
                        break
            converged = ok

    # Compute exact predictor df_eff = trace((X_c^T W X_c + lambda I)^{-1} X_c^T W X_c)
    active_cols = [j for j in range(p) if w[j] > 0.0] if non_negative else all_w_indices
    k_act = len(active_cols)
    if k_act == 0:
        df_eff = 0.0
    else:
        sum_w = sum(w_diag_f)
        if fit_intercept and sum_w > 0.0:
            x_bar = [
                sum(w_diag_f[i] * x_mat[i][col] for i in range(n_obs)) / sum_w
                for col in active_cols
            ]
            x_eff = [
                [x_mat[i][col] - x_bar[idx] for idx, col in enumerate(active_cols)]
                for i in range(n_obs)
            ]
        else:
            x_eff = [[x_mat[i][col] for col in active_cols] for i in range(n_obs)]

        info_mat = [[0.0] * k_act for _ in range(k_act)]
        for i in range(n_obs):
            wi = w_diag_f[i]
            row = x_eff[i]
            for r in range(k_act):
                wr = wi * row[r]
                for c in range(r, k_act):
                    val = wr * row[c]
                    info_mat[r][c] += val
                    if r != c:
                        info_mat[c][r] += val

        pen_mat = [
            [
                info_mat[r][c] + (ridge_lambda if r == c else 0.0)
                for c in range(k_act)
            ]
            for r in range(k_act)
        ]
        inv_pen = _invert_damped(pen_mat)
        df_eff = sum(
            sum(inv_pen[r][c] * info_mat[c][r] for c in range(k_act))
            for r in range(k_act)
        )

    # Hessian-based standard errors on weights
    h_final = _build_hessian_subset(
        x_mat, w_diag_f, all_w_indices, ridge_lambda, fit_intercept
    )
    inv_h_final = _invert_damped(h_final)
    offset = 1 if fit_intercept else 0
    se_weights = [
        0.0
        if (non_negative and w[j] == 0.0)
        else math.sqrt(max(0.0, inv_h_final[offset + j][offset + j]))
        for j in range(p)
    ]

    return {
        "intercept": b0,
        "weights": w,
        "converged": converged,
        "iterations": iterations,
        "df_eff": df_eff,
        "se_weights": se_weights,
    }


def predict_logistic_proba(
    X: Sequence[Sequence[float]],
    intercept: float,
    weights: Sequence[float],
) -> list[float]:
    """Predict logistic probabilities sigma(intercept + X @ weights)."""
    p = len(weights)
    probs: list[float] = []
    for idx, row in enumerate(X):
        if len(row) != p:
            raise ValueError(f"X[{idx}] has {len(row)} columns, expected {p}")
        eta = float(intercept) + sum(float(xi) * float(wi) for xi, wi in zip(row, weights))
        probs.append(_sigmoid(eta))
    return probs


def fit_calibration_slope(
    linear_predictor: Sequence[float],
    y_true: Sequence[int],
) -> dict[str, Any]:
    """Fit logistic recalibration logit(p) = intercept + slope * linear_predictor."""
    if len(linear_predictor) != len(y_true):
        raise ValueError("linear_predictor and y_true must have equal length")
    y_bin = _validate_binary_y(y_true)
    lp = [float(v) for v in linear_predictor]
    if max(lp) - min(lp) == 0.0:
        y_sum = sum(y_bin)
        intercept = math.log((y_sum + 0.5) / (len(y_bin) - y_sum + 0.5))
        return {
            "intercept": intercept,
            "slope": 0.0,
            "se_slope": float("inf"),
            "converged": False,
        }

    fit = fit_logistic_newton(
        [[v] for v in lp],
        y_bin,
        ridge_lambda=0.0,
        fit_intercept=True,
        non_negative=False,
    )
    return {
        "intercept": fit["intercept"],
        "slope": fit["weights"][0],
        "se_slope": fit["se_weights"][0],
        "converged": fit["converged"],
    }


def stratified_kfold_splits(
    y: Sequence[int],
    n_splits: int = 5,
    n_repeats: int = 20,
    seed: int = 20260430,
) -> list[list[tuple[list[int], list[int]]]]:
    """Generate deterministic repeated stratified K-fold splits."""
    y_bin = _validate_binary_y(y, name="y")
    if n_splits < 2:
        raise ValueError("n_splits must be at least 2")
    if n_repeats < 1:
        raise ValueError("n_repeats must be at least 1")
    n_obs = len(y_bin)
    if n_obs < n_splits:
        raise ValueError("Number of samples must be >= n_splits")

    rng = random.Random(seed)
    all_repeats: list[list[tuple[list[int], list[int]]]] = []

    for _ in range(n_repeats):
        pos_idx = [i for i, val in enumerate(y_bin) if val == 1]
        neg_idx = [i for i, val in enumerate(y_bin) if val == 0]
        rng.shuffle(pos_idx)
        rng.shuffle(neg_idx)

        folds: list[list[int]] = [[] for _ in range(n_splits)]
        for k, idx in enumerate(pos_idx):
            folds[k % n_splits].append(idx)
        for k, idx in enumerate(neg_idx):
            folds[n_splits - 1 - (k % n_splits)].append(idx)

        repeat_splits: list[tuple[list[int], list[int]]] = []
        for fold in folds:
            val_idx = sorted(fold)
            val_set = set(val_idx)
            train_idx = [i for i in range(n_obs) if i not in val_set]
            repeat_splits.append((train_idx, val_idx))
        all_repeats.append(repeat_splits)

    return all_repeats


def check_band_ordering(
    bands: Sequence[str],
    y_true: Sequence[int],
    z: float = 1.96,
    band_order: Sequence[str] = ("High", "Medium", "Low"),
) -> dict[str, Any]:
    """Verify FR-41 band ordering: no lower-risk band rises above a higher band beyond CI."""
    if len(bands) != len(y_true):
        raise ValueError("bands and y_true must have equal length")
    y_bin = _validate_binary_y(y_true)
    order_list = list(band_order)
    order_set = set(order_list)

    counts: dict[str, int] = {b: 0 for b in order_list}
    events: dict[str, int] = {b: 0 for b in order_list}
    for b, y_val in zip(bands, y_bin):
        if b not in order_set:
            raise ValueError(f"Unknown band {b!r}; expected one of {order_list}")
        counts[b] += 1
        events[b] += y_val

    band_stats: dict[str, dict[str, Any]] = {}
    for b in order_list:
        n_b = counts[b]
        e_b = events[b]
        if n_b == 0:
            band_stats[b] = {
                "n": 0,
                "events": 0,
                "rate": None,
                "ci_low": None,
                "ci_high": None,
            }
        else:
            ci_low, ci_high = wilson_ci(e_b, n_b, z=z)
            band_stats[b] = {
                "n": n_b,
                "events": e_b,
                "rate": e_b / n_b,
                "ci_low": ci_low,
                "ci_high": ci_high,
            }

    violations: list[dict[str, Any]] = []
    for i in range(len(order_list)):
        high_name = order_list[i]
        high_stat = band_stats[high_name]
        if high_stat["n"] == 0:
            continue
        for j in range(i + 1, len(order_list)):
            low_name = order_list[j]
            low_stat = band_stats[low_name]
            if low_stat["n"] == 0:
                continue
            if low_stat["ci_low"] > high_stat["ci_high"]:
                violations.append(
                    {
                        "higher_band": high_name,
                        "lower_band": low_name,
                        "higher_ci_high": high_stat["ci_high"],
                        "lower_ci_low": low_stat["ci_low"],
                    }
                )

    return {
        "bands": band_stats,
        "band_order": order_list,
        "violations": violations,
        "passed": len(violations) == 0,
    }


def naive_single_feature_baselines(
    feature_cols: dict[str, Sequence[float | int | None]],
    y_true: Sequence[int],
) -> dict[str, dict[str, Any]]:
    """Compute per-feature DeLong AUC diagnostics ignoring None/NaN values."""
    y_bin = _validate_binary_y(y_true)
    n_total = len(y_bin)
    results: dict[str, dict[str, Any]] = {}

    for col_name, values in feature_cols.items():
        if len(values) != n_total:
            raise ValueError(f"Feature column {col_name!r} length {len(values)} != {n_total}")
        y_sub: list[int] = []
        x_sub: list[float] = []
        for y_val, raw in zip(y_bin, values):
            if raw is None:
                continue
            fval = float(raw)
            if math.isnan(fval):
                continue
            y_sub.append(y_val)
            x_sub.append(fval)

        n_valid = len(x_sub)
        n_missing = n_total - n_valid
        n_pos = sum(y_sub)
        n_neg = n_valid - n_pos

        if n_pos == 0 or n_neg == 0:
            results[col_name] = {
                "auc": None,
                "se": None,
                "ci_low": None,
                "ci_high": None,
                "n_pos": n_pos,
                "n_neg": n_neg,
                "n_valid": n_valid,
                "n_missing": n_missing,
                "status": "insufficient_variation",
            }
        else:
            metrics = delong_auc_ci(y_sub, x_sub)
            metrics["n_valid"] = n_valid
            metrics["n_missing"] = n_missing
            metrics["status"] = "ok"
            results[col_name] = metrics

    return results


def canonical_sha256_file(path: str | Path) -> str:
    """Return lowercase hex SHA-256 digest of the file bytes at path."""
    file_path = Path(path)
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_preregistration_lock(
    prereg_path: str | Path,
    hashes_path: str | Path,
) -> dict[str, Any]:
    """Verify preregistration.json schema and SHA-256 lock against holdout-hashes.json."""
    errors: list[str] = []
    prereg_file = Path(prereg_path)
    hashes_file = Path(hashes_path)

    actual_prereg_sha: str | None = None
    expected_prereg_sha: str | None = None
    holdout_sha256s: dict[str, str] = {}

    if not prereg_file.is_file():
        errors.append(f"Missing preregistration file: {prereg_file}")
    else:
        actual_prereg_sha = canonical_sha256_file(prereg_file)
        try:
            prereg_obj = json.loads(prereg_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid preregistration JSON: {exc}")
            prereg_obj = None

        if isinstance(prereg_obj, dict):
            required_keys = (
                "seed",
                "cv",
                "max_attempts",
                "attempts",
                "riley_budget",
                "eligibility_gate",
                "tie_rule",
                "horizon_rule",
                "research_weights",
            )
            for key in required_keys:
                if key not in prereg_obj:
                    errors.append(f"preregistration.json missing key: {key}")
            attempts = prereg_obj.get("attempts")
            max_attempts = prereg_obj.get("max_attempts")
            if not isinstance(attempts, list) or not isinstance(max_attempts, int):
                errors.append("preregistration attempts/max_attempts invalid")
            elif max_attempts > 12 or len(attempts) > max_attempts:
                errors.append("preregistration exceeds 12-attempt cap")
        elif prereg_obj is not None:
            errors.append("preregistration.json must be a JSON object")

    if not hashes_file.is_file():
        errors.append(f"Missing holdout-hashes file: {hashes_file}")
    else:
        try:
            hashes_obj = json.loads(hashes_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid holdout-hashes JSON: {exc}")
            hashes_obj = None

        if isinstance(hashes_obj, dict):
            raw_expected = hashes_obj.get("preregistration_sha256")
            if isinstance(raw_expected, str):
                expected_prereg_sha = raw_expected
            else:
                errors.append("holdout-hashes.json missing preregistration_sha256")

            if (
                actual_prereg_sha is not None
                and expected_prereg_sha is not None
                and (
                    not _SHA256_HEX_RE.match(expected_prereg_sha)
                    or actual_prereg_sha != expected_prereg_sha
                )
            ):
                errors.append(
                    "preregistration.json SHA-256 mismatch against holdout-hashes.json"
                )

            raw_holdouts = hashes_obj.get("holdouts") or hashes_obj.get("holdout_sha256s")
            if not isinstance(raw_holdouts, dict):
                errors.append("holdout-hashes.json missing holdouts map")
            else:
                for name in ("H_realistic", "H_null", "H_shift"):
                    entry = raw_holdouts.get(name)
                    digest = entry.get("sha256") if isinstance(entry, dict) else entry
                    if not isinstance(digest, str) or not _SHA256_HEX_RE.match(digest):
                        errors.append(f"Invalid or missing SHA-256 for holdout {name}")
                    else:
                        holdout_sha256s[name] = digest
        elif hashes_obj is not None:
            errors.append("holdout-hashes.json must be a JSON object")

    return {
        "valid": len(errors) == 0,
        "preregistration_sha256": actual_prereg_sha,
        "expected_preregistration_sha256": expected_prereg_sha,
        "holdout_sha256s": holdout_sha256s,
        "errors": errors,
    }
