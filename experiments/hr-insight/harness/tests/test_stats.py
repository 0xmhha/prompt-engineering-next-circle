"""Unit tests with hand-calculated exact values for pure-stdlib research statistics."""

from __future__ import annotations

import math
import statistics
import sys
import tempfile
import unittest
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(EXP_DIR))

from harness.stats import (  # noqa: E402
    brier_score,
    brier_skill_score,
    canonical_sha256_file,
    check_band_ordering,
    delong_auc_ci,
    fit_calibration_slope,
    fit_logistic_newton,
    naive_single_feature_baselines,
    predict_logistic_proba,
    stratified_kfold_splits,
    wilson_ci,
)


class TestDeLongAucCi(unittest.TestCase):
    """Exact tie-aware DeLong AUC, SE, and 95% CI tests."""

    def test_hand_calculated_ties_small_example(self) -> None:
        y_true = [1, 1, 0, 0, 0]
        y_score = [3.0, 2.0, 2.0, 1.0, 0.0]
        res = delong_auc_ci(y_true, y_score, alpha=0.05)

        expected_auc = 11.0 / 12.0
        expected_se = math.sqrt(1.0 / 72.0)
        z = statistics.NormalDist().inv_cdf(0.975)
        expected_low = max(0.0, expected_auc - z * expected_se)
        expected_high = min(1.0, expected_auc + z * expected_se)

        self.assertEqual(res["n_pos"], 2)
        self.assertEqual(res["n_neg"], 3)
        self.assertAlmostEqual(res["auc"], expected_auc, places=12)
        self.assertAlmostEqual(res["se"], expected_se, places=12)
        self.assertAlmostEqual(res["ci_low"], expected_low, places=12)
        self.assertAlmostEqual(res["ci_high"], expected_high, places=12)

    def test_hand_calculated_interior_ci_with_ties(self) -> None:
        # 4x replicated version of [4,3,2,1] pos vs [3,2,1,0] neg -> m=16, n=16
        y_true = [1] * 16 + [0] * 16
        y_score = [4, 3, 2, 1] * 4 + [3, 2, 1, 0] * 4
        res = delong_auc_ci(y_true, y_score, alpha=0.05)

        expected_auc = 23.0 / 32.0
        expected_se = math.sqrt(59.0 / 7680.0)
        z = statistics.NormalDist().inv_cdf(0.975)
        expected_low = expected_auc - z * expected_se
        expected_high = expected_auc + z * expected_se

        self.assertEqual(res["n_pos"], 16)
        self.assertEqual(res["n_neg"], 16)
        self.assertAlmostEqual(res["auc"], expected_auc, places=12)
        self.assertAlmostEqual(res["se"], expected_se, places=12)
        self.assertAlmostEqual(res["ci_low"], expected_low, places=12)
        self.assertAlmostEqual(res["ci_high"], expected_high, places=12)
        self.assertGreater(res["ci_low"], 0.5)
        self.assertLess(res["ci_high"], 1.0)

    def test_degenerate_all_equal_scores(self) -> None:
        res = delong_auc_ci([1, 1, 0, 0, 0], [5.0, 5.0, 5.0, 5.0, 5.0])
        self.assertAlmostEqual(res["auc"], 0.5, places=12)
        self.assertAlmostEqual(res["se"], 0.0, places=12)
        self.assertAlmostEqual(res["ci_low"], 0.5, places=12)
        self.assertAlmostEqual(res["ci_high"], 0.5, places=12)

    def test_single_positive_single_negative(self) -> None:
        res = delong_auc_ci([1, 0], [0.9, 0.1])
        self.assertAlmostEqual(res["auc"], 1.0, places=12)
        self.assertAlmostEqual(res["se"], 0.0, places=12)

    def test_reversed_scores_complement_auc_and_preserve_se(self) -> None:
        y = [1, 1, 1, 0, 0, 0, 0]
        s = [5.0, 3.0, 2.0, 3.0, 2.0, 1.0, 0.0]
        r_pos = delong_auc_ci(y, s)
        r_neg = delong_auc_ci(y, [-v for v in s])
        self.assertAlmostEqual(r_pos["auc"] + r_neg["auc"], 1.0, places=12)
        self.assertAlmostEqual(r_pos["se"], r_neg["se"], places=12)

    def test_invalid_inputs_raise(self) -> None:
        with self.assertRaises(ValueError):
            delong_auc_ci([], [])
        with self.assertRaises(ValueError):
            delong_auc_ci([1, 1, 1], [0.1, 0.2, 0.3])
        with self.assertRaises(ValueError):
            delong_auc_ci([0, 0, 0], [0.1, 0.2, 0.3])
        with self.assertRaises(ValueError):
            delong_auc_ci([1, 0], [0.1])


class TestBrierAndWilson(unittest.TestCase):
    """Brier score, Brier Skill Score, and Wilson score CI."""

    def test_brier_and_skill_score(self) -> None:
        y_true = [1, 0, 1, 0]
        y_prob = [0.8, 0.2, 0.6, 0.4]
        self.assertAlmostEqual(brier_score(y_true, y_prob), 0.10, places=12)
        self.assertAlmostEqual(brier_skill_score(y_true, y_prob), 0.60, places=12)

    def test_brier_constant_climatology_zero_skill(self) -> None:
        y_true = [1, 0, 0, 0]
        y_prob = [0.25, 0.25, 0.25, 0.25]
        self.assertAlmostEqual(brier_skill_score(y_true, y_prob), 0.0, places=12)

    def test_brier_degenerate_constant_outcome_safe(self) -> None:
        self.assertAlmostEqual(brier_skill_score([0, 0, 0], [0.0, 0.0, 0.0]), 0.0, places=12)

    def test_wilson_ci_exact(self) -> None:
        low, high = wilson_ci(6, 20, z=1.96)
        # Hand-check: p_hat=0.3, z^2=3.8416, denom=1+3.8416/20=1.19208
        z2 = 1.96 * 1.96
        denom = 1.0 + z2 / 20.0
        center = (0.30 + z2 / 40.0) / denom
        half = 1.96 * math.sqrt(0.30 * 0.70 / 20.0 + z2 / (4.0 * 400.0)) / denom
        self.assertAlmostEqual(low, center - half, places=12)
        self.assertAlmostEqual(high, center + half, places=12)

        low0, high0 = wilson_ci(0, 10, z=1.96)
        self.assertEqual(low0, 0.0)
        self.assertGreater(high0, 0.0)


class TestLogisticNewtonAndRidge(unittest.TestCase):
    """Exact Newton-Raphson MLE, calibration slope, Ridge shrinkage, and M2 non-negativity."""

    def test_closed_form_symmetric_mle_and_calibration_slope(self) -> None:
        X = [[-1.0]] * 4 + [[1.0]] * 4
        y = [1, 0, 0, 0, 1, 1, 1, 0]
        fit = fit_logistic_newton(X, y, ridge_lambda=0.0, fit_intercept=True)
        self.assertTrue(fit["converged"])
        self.assertAlmostEqual(fit["intercept"], 0.0, places=9)
        self.assertAlmostEqual(fit["weights"][0], math.log(3.0), places=9)
        self.assertAlmostEqual(fit["se_weights"][0], math.sqrt(2.0 / 3.0), places=9)
        self.assertAlmostEqual(fit["df_eff"], 1.0, places=9)

        probs = predict_logistic_proba(X, fit["intercept"], fit["weights"])
        for p in probs[:4]:
            self.assertAlmostEqual(p, 0.25, places=9)
        for p in probs[4:]:
            self.assertAlmostEqual(p, 0.75, places=9)

        cal = fit_calibration_slope([-1.0] * 4 + [1.0] * 4, y)
        self.assertTrue(cal["converged"])
        self.assertAlmostEqual(cal["intercept"], 0.0, places=9)
        self.assertAlmostEqual(cal["slope"], math.log(3.0), places=9)
        self.assertAlmostEqual(cal["se_slope"], math.sqrt(2.0 / 3.0), places=9)

    def test_prior_centered_ridge_shrinkage_and_df_eff_monotonicity(self) -> None:
        X = [
            [-1.2, -0.4],
            [-0.8, -1.1],
            [-1.0, 0.2],
            [-0.5, -0.7],
            [0.4, 0.9],
            [1.1, 0.6],
            [0.9, 1.3],
            [1.3, 0.8],
            [-0.3, -0.5],
            [0.6, 0.2],
        ]
        y = [0, 0, 0, 0, 1, 1, 1, 1, 1, 0]
        prior = [2.0, 1.5]
        lambdas = [0.0, 0.5, 2.0, 8.0, 32.0, 128.0]

        df_values: list[float] = []
        dists: list[float] = []
        for lam in lambdas:
            res = fit_logistic_newton(
                X,
                y,
                ridge_lambda=lam,
                prior_weights=prior,
                fit_intercept=True,
            )
            self.assertTrue(res["converged"])
            df_values.append(res["df_eff"])
            dist = math.sqrt(sum((w - p) ** 2 for w, p in zip(res["weights"], prior)))
            dists.append(dist)

        self.assertAlmostEqual(df_values[0], 2.0, places=9)
        for a, b in zip(df_values, df_values[1:]):
            self.assertGreater(a, b)
        for a, b in zip(dists, dists[1:]):
            self.assertGreater(a, b)
        self.assertLess(dists[-1], 0.15)

    def test_non_negative_m2_active_set_clamps_negative_signal(self) -> None:
        # Exact symmetric 2x2 factorial design:
        # (-1,-1): 2/4 pos (p=1/2); (-1,+1): 1/8 pos (p=1/8);
        # (+1,-1): 7/8 pos (p=7/8); (+1,+1): 2/4 pos (p=1/2).
        # Unconstrained closed-form MLE: b0=0, w0 = 0.5*ln(7) > 0, w1 = -0.5*ln(7) < 0.
        # Constrained w >= 0 closed-form KKT solution: b0=0, w0 = ln(3), w1 = 0.0, dL/dw1 = 4.0.
        X = (
            [[-1.0, -1.0]] * 4
            + [[-1.0, 1.0]] * 8
            + [[1.0, -1.0]] * 8
            + [[1.0, 1.0]] * 4
        )
        y = (
            [1] * 2 + [0] * 2
            + [1] * 1 + [0] * 7
            + [1] * 7 + [0] * 1
            + [1] * 2 + [0] * 2
        )

        unconstrained = fit_logistic_newton(X, y, ridge_lambda=0.0, non_negative=False)
        self.assertTrue(unconstrained["converged"])
        self.assertAlmostEqual(unconstrained["intercept"], 0.0, places=9)
        self.assertAlmostEqual(unconstrained["weights"][0], 0.5 * math.log(7.0), places=9)
        self.assertAlmostEqual(unconstrained["weights"][1], -0.5 * math.log(7.0), places=9)

        constrained = fit_logistic_newton(X, y, ridge_lambda=0.0, non_negative=True)
        self.assertTrue(constrained["converged"])
        self.assertAlmostEqual(constrained["intercept"], 0.0, places=9)
        self.assertAlmostEqual(constrained["weights"][0], math.log(3.0), places=9)
        self.assertEqual(constrained["weights"][1], 0.0)
        self.assertAlmostEqual(constrained["df_eff"], 1.0, places=9)

        # Verify exact KKT gradient condition at the constrained solution
        probs = predict_logistic_proba(X, constrained["intercept"], constrained["weights"])
        grad_b0 = sum((p - yi) for p, yi in zip(probs, y))
        grad_w0 = sum(x[0] * (p - yi) for x, p, yi in zip(X, probs, y))
        grad_w1 = sum(x[1] * (p - yi) for x, p, yi in zip(X, probs, y))
        self.assertAlmostEqual(grad_b0, 0.0, places=8)
        self.assertAlmostEqual(grad_w0, 0.0, places=8)
        self.assertAlmostEqual(grad_w1, 4.0, places=8)

        # Both negative features -> both clamped to 0.0
        X_neg = [[-row[0], row[1]] for row in X]
        both_clamped = fit_logistic_newton(X_neg, y, ridge_lambda=0.0, non_negative=True)
        self.assertTrue(both_clamped["converged"])
        self.assertEqual(both_clamped["weights"], [0.0, 0.0])
        self.assertAlmostEqual(both_clamped["intercept"], 0.0, places=9)
        self.assertAlmostEqual(both_clamped["df_eff"], 0.0, places=9)

        # Both positive features -> matches unconstrained solution
        X_pos = [[row[0], -row[1]] for row in X]
        un_pos = fit_logistic_newton(X_pos, y, ridge_lambda=0.0, non_negative=False)
        nn_pos = fit_logistic_newton(X_pos, y, ridge_lambda=0.0, non_negative=True)
        self.assertTrue(nn_pos["converged"])
        self.assertAlmostEqual(nn_pos["weights"][0], un_pos["weights"][0], places=9)
        self.assertAlmostEqual(nn_pos["weights"][1], un_pos["weights"][1], places=9)
        self.assertAlmostEqual(nn_pos["df_eff"], 2.0, places=9)

    def test_fit_intercept_false_ridge_df_eff(self) -> None:
        X = [[-1.0]] * 4 + [[1.0]] * 4
        y = [1, 0, 0, 0, 1, 1, 1, 0]
        res0 = fit_logistic_newton(X, y, ridge_lambda=0.0, fit_intercept=False)
        res4 = fit_logistic_newton(X, y, ridge_lambda=4.0, fit_intercept=False)
        self.assertTrue(res0["converged"])
        self.assertEqual(res0["intercept"], 0.0)
        self.assertAlmostEqual(res0["weights"][0], math.log(3.0), places=9)
        self.assertAlmostEqual(res0["df_eff"], 1.0, places=9)
        self.assertLess(res4["df_eff"], res0["df_eff"])
        self.assertLess(abs(res4["weights"][0]), abs(res0["weights"][0]))


class TestStratifiedSplitsAndBandOrderingAndBaselines(unittest.TestCase):
    """Repeated stratified CV splits, FR-41 band ordering, baselines, and file SHA-256."""

    def test_stratified_kfold_splits_deterministic_and_balanced(self) -> None:
        y = [1] * 22 + [0] * 161  # 183 active employees
        s1 = stratified_kfold_splits(y, n_splits=5, n_repeats=20, seed=20260430)
        s2 = stratified_kfold_splits(y, n_splits=5, n_repeats=20, seed=20260430)
        s3 = stratified_kfold_splits(y, n_splits=5, n_repeats=20, seed=999)

        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)
        self.assertEqual(len(s1), 20)

        all_indices = list(range(len(y)))
        for repeat in s1:
            self.assertEqual(len(repeat), 5)
            seen_val: list[int] = []
            pos_counts: list[int] = []
            neg_counts: list[int] = []
            for train_idx, val_idx in repeat:
                self.assertEqual(set(train_idx) & set(val_idx), set())
                self.assertEqual(sorted(train_idx + val_idx), all_indices)
                seen_val.extend(val_idx)
                pos_counts.append(sum(y[i] for i in val_idx))
                neg_counts.append(sum(1 - y[i] for i in val_idx))
            self.assertEqual(sorted(seen_val), all_indices)
            self.assertLessEqual(max(pos_counts) - min(pos_counts), 1)
            self.assertLessEqual(max(neg_counts) - min(neg_counts), 1)

    def test_band_ordering_monotone_noisy_and_inverted(self) -> None:
        # Monotone passes
        bands_ok = ["High"] * 20 + ["Medium"] * 40 + ["Low"] * 100
        y_ok = ([1] * 8 + [0] * 12) + ([1] * 8 + [0] * 32) + ([1] * 10 + [0] * 90)
        res_ok = check_band_ordering(bands_ok, y_ok)
        self.assertTrue(res_ok["passed"])
        self.assertAlmostEqual(res_ok["bands"]["High"]["rate"], 0.40, places=9)
        self.assertAlmostEqual(res_ok["bands"]["Medium"]["rate"], 0.20, places=9)
        self.assertAlmostEqual(res_ok["bands"]["Low"]["rate"], 0.10, places=9)

        # Mild noise within overlapping 95% Wilson CI passes
        y_noisy = ([1] * 4 + [0] * 16) + ([1] * 9 + [0] * 31) + ([1] * 10 + [0] * 90)
        res_noisy = check_band_ordering(bands_ok, y_noisy)
        self.assertTrue(res_noisy["passed"])

        # Clear inversion beyond Wilson CI fails
        y_bad = ([1] * 1 + [0] * 19) + ([1] * 22 + [0] * 18) + ([1] * 10 + [0] * 90)
        res_bad = check_band_ordering(bands_ok, y_bad)
        self.assertFalse(res_bad["passed"])
        self.assertGreater(len(res_bad["violations"]), 0)

        # Empty band handled cleanly and unknown band raises
        res_empty = check_band_ordering(["High", "High", "Low", "Low"], [1, 0, 0, 0])
        self.assertEqual(res_empty["bands"]["Medium"]["n"], 0)
        self.assertIsNone(res_empty["bands"]["Medium"]["rate"])
        self.assertTrue(res_empty["passed"])
        with self.assertRaises(ValueError):
            check_band_ordering(["Unknown", "Low"], [1, 0])

    def test_naive_single_feature_baselines_ignore_missing(self) -> None:
        y = [1, 1, 0, 0, 0, 1]
        cols = {
            "S1": [1.0, 1.0, 0.0, None, 0.0, float("nan")],
            "constant_valid": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
            "only_one_class_valid": [1.0, 1.0, None, None, None, 1.0],
        }
        out = naive_single_feature_baselines(cols, y)
        self.assertAlmostEqual(out["S1"]["auc"], 1.0, places=12)
        self.assertEqual(out["S1"]["n_valid"], 4)
        self.assertEqual(out["S1"]["n_missing"], 2)
        self.assertAlmostEqual(out["constant_valid"]["auc"], 0.5, places=12)
        self.assertIsNone(out["only_one_class_valid"]["auc"])

    def test_canonical_sha256_file_matches_raw_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.bin"
            p.write_bytes(b"hr-insight-test-bytes")
            self.assertEqual(
                canonical_sha256_file(p),
                "4e7d7681ffa3f4748f22e1a90d6a07c66179d9744c496bbad3b7f53c8ffa35db",
            )


if __name__ == "__main__":
    unittest.main()
