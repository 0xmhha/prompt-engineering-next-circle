"""TDD tests for pure-stdlib M0 PCA/power-iteration, linear NA scoring, calibration, and D30 bands."""

from __future__ import annotations

import math
import statistics
import sys
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


class TestModelMath(unittest.TestCase):
    """TDD tests for model.py core scoring, calibration, and D30 banding math."""

    def test_m0_constants_exported(self) -> None:
        from hr_insight.model import (
            M0_DEFAULT_MAX_ITER,
            M0_DEFAULT_TOL,
            M0_MIN_POSITIVE_LOADINGS,
        )

        self.assertEqual(M0_DEFAULT_TOL, 1e-10)
        self.assertEqual(M0_DEFAULT_MAX_ITER, 500)
        self.assertEqual(M0_MIN_POSITIVE_LOADINGS, 3)

    def test_m0_power_iteration_matches_analytical_3x3_eigenvector(self) -> None:
        from hr_insight.model import fit_m0_weights, score_m0

        # Construct 4 rows in R^3 where features A, B, C form an exact rank-2 structure
        # with known correlation matrix:
        # Take orthogonal zero-mean unit-norm columns u1, u2:
        # u1 = [1, 1, -1, -1] / 2
        # u2 = [1, -1, 1, -1] / 2
        # A = sqrt(0.8)*u1 + sqrt(0.2)*u2
        # B = sqrt(0.8)*u1 + sqrt(0.2)*(-u2)  -> wait: let's build exact correlation matrix!
        # Better: u1=[1,1,-1,-1]/2, u2=[1,-1,1,-1]/2, u3=[1,-1,-1,1]/2
        # A = sqrt(0.9)*u1 + sqrt(0.1)*u2
        # B = sqrt(0.9)*u1 - sqrt(0.1)*u2
        # C = u1
        # Wait: let's make C = sqrt(0.5)*u1 + sqrt(0.5)*u3 so all 3 are distinct and positive!
        # Let's check exact sample correlation matrix of [A, B, C]:
        # Wait: with A=0.8*u1+0.6*u2, B=0.8*u1+0.6*u2? No, make A,B,C linearly independent:
        # Simple analytical symmetric case: equal correlation rho = 0.5 between A, B, C!
        # For compound symmetry (all pairwise correlations = 0.5):
        # Eigenvalues are: lambda_1 = 1 + 2*0.5 = 2.0 (var explained = 2/3 * 100 = 66.6667%)
        # Eigenvector v_1 = [1, 1, 1] / sqrt(3) = [0.577350269..., 0.577350269..., 0.577350269...]!
        # Let's construct 4 rows with exact pairwise correlation 0.5:
        # In R^4: u0=[1,1,-1,-1], u1=[1,-1,1,-1], u2=[1,-1,-1,1] (all orthogonal, zero mean, norm 2)
        # x_i = u0 + u_i -> correlation between x_i and x_j (i != j) = (4) / (sqrt(8)*sqrt(8)) = 0.5!
        u0 = [1.0, 1.0, -1.0, -1.0]
        u1 = [1.0, -1.0, 1.0, -1.0]
        u2 = [1.0, -1.0, -1.0, 1.0]
        #Wait: u0 + u0 for A? No, we need 4th dimension -> use 8 rows with Walsh columns so we have u0, u1, u2, u3!
        rows = []
        for i in range(8):
            s0 = 1.0 if (i & 1) else -1.0
            s1 = 1.0 if (i & 2) else -1.0
            s2 = 1.0 if (i & 4) else -1.0
            # Include an extra bit via index parity? No, use s0, s1, s2, s0*s1*s2 (all 4 orthogonal on 8 points!)
            s3 = s0 * s1 * s2
            rows.append({"A": s0 + s1, "B": s0 + s2, "C": s0 + s3})

        # Verify: each column has mean 0, dot(A,B)=sum(s0^2)=8, norm^2=16 -> exact corr = 0.5!
        state = fit_m0_weights(
            rows,
            ["A", "B", "C"],
            {"A": 3.0, "B": 1.0, "C": 1.0},  # asymmetric init to confirm power iter converges to 1/sqrt(3)
        )
        expected_w = 1.0 / math.sqrt(3.0)
        self.assertFalse(state["fallback_used"])
        self.assertAlmostEqual(state["var_explained_pct"], (2.0 / 3.0) * 100.0, places=8)
        for k in ("A", "B", "C"):
            self.assertAlmostEqual(state["weights"][k], expected_w, places=8)
        self.assertEqual(state["clamped_features"], [])
        self.assertEqual(state["zero_variance_features"], [])
        self.assertAlmostEqual(state["max_feature_energy_share"], 1.0 / 3.0, places=8)
        self.assertEqual(state["active_loadings_gt_0_10"], 3)

        scores = score_m0(rows, state)
        self.assertEqual(len(scores), 8)
        self.assertAlmostEqual(sum(scores) / len(scores), 0.0, places=10)
        self.assertAlmostEqual(statistics.stdev(scores), 1.0, places=10)

    def test_m0_clamping_zero_variance_and_fallback(self) -> None:
        from hr_insight.model import fit_m0_weights, score_m0

        # 4 features + 1 constant zero-variance feature Z:
        # A, B, C strongly positively correlated; D negatively correlated with (A, B, C)
        rows = []
        for i in range(16):
            s0 = 1.0 if (i & 1) else -1.0
            s1 = 1.0 if (i & 2) else -1.0
            s2 = 1.0 if (i & 4) else -1.0
            s3 = 1.0 if (i & 8) else -1.0
            rows.append(
                {
                    "A": 2.0 * s0 + 0.5 * s1,
                    "B": 2.0 * s0 + 0.5 * s2,
                    "C": 2.0 * s0 + 0.5 * s3,
                    "D": -2.0 * s0 + 0.5 * (s1 * s2),
                    "Z": 1.0,  # constant zero-variance
                }
            )
        state = fit_m0_weights(
            rows,
            ["A", "B", "C", "D", "Z"],
            {"A": 2.0, "B": 2.0, "C": 1.0, "D": 1.0, "Z": 1.0},
            min_positive=3,
        )
        self.assertIn("Z", state["zero_variance_features"])
        self.assertIn("D", state["clamped_features"])
        self.assertEqual(state["weights"]["D"], 0.0)
        self.assertEqual(state["weights"]["Z"], 0.0)
        self.assertFalse(state["fallback_used"])
        norm_sq = sum(w * w for w in state["weights"].values())
        self.assertAlmostEqual(norm_sq, 1.0, places=10)

        # Now enforce min_positive=4 so 3 remaining positive loadings < 4 -> triggers fallback!
        fb_state = fit_m0_weights(
            rows,
            ["A", "B", "C", "D", "Z"],
            {"A": 2.0, "B": 2.0, "C": 1.0, "D": 1.0, "Z": 1.0},
            min_positive=4,
        )
        self.assertTrue(fb_state["fallback_used"])
        rw_norm = math.sqrt(4 + 4 + 1 + 1 + 1)
        self.assertAlmostEqual(fb_state["weights"]["A"], 2.0 / rw_norm, places=10)
        self.assertAlmostEqual(fb_state["weights"]["D"], 1.0 / rw_norm, places=10)
        fb_scores = score_m0(rows, fb_state)
        self.assertAlmostEqual(sum(fb_scores) / len(fb_scores), 0.0, places=10)
        self.assertAlmostEqual(statistics.stdev(fb_scores), 1.0, places=10)

    def test_score_linear_model_all_four_na_strategies(self) -> None:
        from hr_insight.model import score_linear_model

        rows = [
            {"S1": 1.0, "S2a": 0.0, "S4": 0.5, "S5": None},
            {"S1": 0.0, "S2a": 1.0, "S4": 1.0, "S5": 1.0},
        ]
        weights = {"S1": 2.0, "S2a": 3.0, "S4": 2.0, "S5": 2.0}
        max_weights = {"S1": 2.0, "S2a": 3.0, "S4": 2.0, "S5": 2.0}
        means = {"S1": 0.5, "S2a": 0.5, "S4": 0.75, "S5": 0.25}
        stds = {"S1": 0.5, "S2a": 0.5, "S4": 0.25, "S5": 0.5}

        # 1. unscaled: row0 = 1*2 + 0*3 + 0.5*2 + 0 = 3.0; row1 = 0 + 3 + 2 + 2 = 7.0
        self.assertEqual(score_linear_model(rows, weights, na_strategy="unscaled"), [3.0, 7.0])

        # Also check S4_base + S4_sa_bonus resolution from preregistration weights
        prereg_w = {"S1": 2.0, "S2a": 3.0, "S4_base": 1.0, "S4_sa_bonus": 1.0, "S5": 2.0}
        self.assertEqual(score_linear_model(rows, prereg_w, na_strategy="unscaled"), [3.0, 7.0])

        # 2. applicable_normalized: row0 = 3.0 / (2+3+2=7.0); row1 = 7.0 / (2+3+2+2=9.0)
        app = score_linear_model(rows, weights, na_strategy="applicable_normalized", max_weights=max_weights)
        self.assertAlmostEqual(app[0], 3.0 / 7.0)
        self.assertAlmostEqual(app[1], 7.0 / 9.0)

        # 3. neutral_imputation: row0 missing S5 gets mean 0.25 -> 3.0 + 0.25*2 = 3.5
        neut = score_linear_model(rows, weights, na_strategy="neutral_imputation", feature_means=means)
        self.assertAlmostEqual(neut[0], 3.5)
        self.assertAlmostEqual(neut[1], 7.0)

        # 4. standardized_neutral: row0 z = (1, -1, -1, 0) -> 2*1 + 3*(-1) + 2*(-1) + 0 = -3.0
        std_n = score_linear_model(
            rows,
            weights,
            na_strategy="standardized_neutral",
            feature_means=means,
            feature_stds=stds,
        )
        self.assertAlmostEqual(std_n[0], -3.0)
        # row1 z = (-1, 1, 1, 1.5) -> 2*(-1) + 3*(1) + 2*(1) + 2*(1.5) = 6.0
        self.assertAlmostEqual(std_n[1], 6.0)

        with self.assertRaises(ValueError):
            score_linear_model(rows, weights, na_strategy="unknown_mode")

    def test_horizon_rate_bisection_intercept_and_probabilities(self) -> None:
        from hr_insight.model import (
            horizon_rate_from_annual,
            predict_calibrated_probabilities,
            solve_bisection_intercept,
        )

        self.assertAlmostEqual(horizon_rate_from_annual(0.15, 365), 0.15, places=12)
        expected_180 = 1.0 - (1.0 - 0.12) ** (180.0 / 365.0)
        self.assertAlmostEqual(horizon_rate_from_annual(0.12, 180), expected_180, places=12)
        self.assertEqual(horizon_rate_from_annual(0.0, 180), 0.0)
        with self.assertRaises(ValueError):
            horizon_rate_from_annual(-0.01, 180)
        with self.assertRaises(ValueError):
            horizon_rate_from_annual(1.2, 180)

        scores = [0.0, 1.0, 2.0, 3.0, 5.0, 8.0, 10.0]
        slope = 0.35
        linear_terms = [slope * s for s in scores]
        target = horizon_rate_from_annual(0.14, 180)

        intercept = solve_bisection_intercept(linear_terms, target, tol=1e-9, max_iter=200)
        probs = predict_calibrated_probabilities(scores, slope, intercept)
        mean_prob = sum(probs) / len(probs)
        self.assertLess(abs(mean_prob - target), 1e-9)
        self.assertTrue(all(probs[i] < probs[i + 1] for i in range(len(probs) - 1)))

        # Test large shifted linear terms still bracket and converge
        shifted_terms = [100.0 + x for x in linear_terms]
        intercept_shifted = solve_bisection_intercept(shifted_terms, target)
        probs_shifted = predict_calibrated_probabilities([s + 100.0 / slope for s in scores], slope, intercept_shifted)
        self.assertLess(abs(sum(probs_shifted) / len(probs_shifted) - target), 1e-9)

    def test_format_prob_bucket_no_bare_decimals(self) -> None:
        from hr_insight.model import format_prob_bucket

        cases = [
            (0.0, "0-5%"),
            (0.049, "0-5%"),
            (0.05, "5-10%"),
            (0.1234, "10-15%"),
            (0.299, "25-30%"),
            (0.95, "95-100%"),
            (1.0, "95-100%"),
        ]
        for prob, expected in cases:
            out = format_prob_bucket(prob)
            self.assertEqual(out, expected)
            self.assertNotIn(".", out)

    def test_assign_risk_bands_d30_rules_and_edge_cases(self) -> None:
        from hr_insight.model import BandAssignment, assign_risk_bands

        # 1. Clean 20 distinct scores: High=2 (10%), Medium=4 (20%), Low=14 (70%)
        distinct = [float(i) for i in range(20, 0, -1)]
        res1 = assign_risk_bands(distinct)
        self.assertIsInstance(res1, BandAssignment)
        self.assertEqual(res1.counts, {"High": 2, "Medium": 4, "Low": 14})
        self.assertEqual(res1.high_threshold, 19.0)
        self.assertEqual(res1.medium_threshold, 15.0)
        self.assertEqual(res1.ties_placed_lower_high, 0)
        self.assertEqual(res1.ties_placed_lower_medium, 0)
        self.assertFalse(res1.top_tie_banner)

        # 2. Tie straddling 10% High boundary AND 30% Medium boundary (n=20: caps 2 and 6)
        # [10, 9, 9, 9, 8, 7, 7, 6, 5, ...] ->
        # High: [10] (1 <= 2), 9s (3) straddle cap=2 -> ties_placed_lower_high = 3 -> placed in Medium!
        # Medium: [9,9,9,8] (cum=5 <= 6), 7s (2) straddle cap=6 (5+2=7>6) -> ties_placed_lower_medium = 2 -> Low!
        straddle = [10, 9, 9, 9, 8, 7, 7] + [float(i) for i in range(13, 0, -1)]
        # Make sure tail is strictly < 7
        straddle = [10.0, 9.0, 9.0, 9.0, 8.0, 7.0, 7.0] + [6.0 - 0.1 * i for i in range(13)]
        res2 = assign_risk_bands(straddle)
        self.assertEqual(res2.counts, {"High": 1, "Medium": 4, "Low": 15})
        self.assertLessEqual(res2.counts["High"], 2)
        self.assertLessEqual(res2.counts["High"] + res2.counts["Medium"], 6)
        self.assertEqual(res2.ties_placed_lower_high, 3)
        self.assertEqual(res2.ties_placed_lower_medium, 2)
        self.assertFalse(res2.top_tie_banner)

        # 3. Exact cap fill with no straddling tie: [10, 10, 9, 9, ...] (n=20)
        exact_cap = [10.0, 10.0, 9.0, 9.0, 8.0, 8.0, 7.0] + [6.0 - 0.1 * i for i in range(13)]
        res3 = assign_risk_bands(exact_cap)
        self.assertEqual(res3.counts, {"High": 2, "Medium": 4, "Low": 14})
        self.assertEqual(res3.ties_placed_lower_high, 0)
        self.assertEqual(res3.ties_placed_lower_medium, 0)

        # 4. Degenerate top-tie safeguard: top score alone > 10% (3/20 = 15%) -> High + banner
        top_tie = [10.0, 10.0, 10.0, 8.0, 7.0, 6.0] + [5.0 - 0.1 * i for i in range(14)]
        res4 = assign_risk_bands(top_tie)
        self.assertTrue(res4.top_tie_banner)
        self.assertEqual(res4.counts["High"], 3)
        self.assertEqual(res4.counts["Medium"], 3)
        self.assertEqual(res4.counts["Low"], 14)

        # 5. All equal scores -> all in High with top_tie_banner=True
        all_zero = [0.0] * 10
        res5 = assign_risk_bands(all_zero)
        self.assertTrue(res5.top_tie_banner)
        self.assertEqual(res5.counts, {"High": 10, "Medium": 0, "Low": 0})
        self.assertEqual(res5.bands, tuple(["High"] * 10))

        # 6. n=183 preserves <= 10% High and <= 30% High+Medium (D30)
        scores_183 = [float(183 - i) for i in range(183)]
        res6 = assign_risk_bands(scores_183)
        self.assertFalse(res6.top_tie_banner)
        self.assertLessEqual(res6.counts["High"] / 183.0, 0.10)
        self.assertLessEqual((res6.counts["High"] + res6.counts["Medium"]) / 183.0, 0.30)

        # 7. Empty scores
        res0 = assign_risk_bands([])
        self.assertEqual(res0.bands, ())
        self.assertEqual(res0.counts, {"High": 0, "Medium": 0, "Low": 0})

        # 8. Top-tie group > 30% consumes all High + Medium capacity
        huge_top = [10.0, 10.0, 10.0, 10.0, 5.0, 4.0, 3.0, 2.0, 1.0, 0.0]
        res8 = assign_risk_bands(huge_top)
        self.assertTrue(res8.top_tie_banner)
        self.assertEqual(res8.counts, {"High": 4, "Medium": 0, "Low": 6})
        self.assertIsNone(res8.medium_threshold)

    def test_m0_with_missing_values_and_feature_stats_helper(self) -> None:
        from hr_insight.model import compute_feature_stats, fit_m0_weights, score_m0

        rows = [
            {"A": 1.0, "B": 1.0, "C": 1.0},
            {"A": 2.0, "B": 2.0, "C": None},
            {"A": 3.0, "B": 3.0, "C": 3.0},
            {"A": 4.0, "B": 4.0, "C": 4.0},
            {"A": 5.0, "B": None, "C": 5.0},
        ]
        means, stds = compute_feature_stats(rows, ["A", "B", "C"])
        self.assertAlmostEqual(means["A"], 3.0)
        self.assertAlmostEqual(means["B"], 2.5)
        self.assertAlmostEqual(means["C"], 3.25)
        self.assertGreater(stds["C"], 0.0)

        state = fit_m0_weights(rows, ["A", "B", "C"], {"A": 1.0, "B": 1.0, "C": 1.0})
        self.assertFalse(state["fallback_used"])
        scores = score_m0(rows, state)
        self.assertAlmostEqual(sum(scores) / len(scores), 0.0, places=10)
        self.assertAlmostEqual(statistics.stdev(scores), 1.0, places=10)


if __name__ == "__main__":
    unittest.main()
