from __future__ import annotations

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pii_masker.suppress import (
    suppress_band_counts,
    suppress_counts_1d,
    suppress_hierarchy,
    suppress_table_2d,
)


class TestSuppressCounts1D(unittest.TestCase):
    def test_primary_and_complementary_with_deterministic_tie_break(self) -> None:
        self.assertEqual(
            suppress_counts_1d({"A": 3, "B": 12, "C": 8}),
            {"A", "C"},
        )
        # Deterministic tie-break by sorted key when B == C == 8
        self.assertEqual(
            suppress_counts_1d({"A": 3, "C": 8, "B": 8}),
            {"A", "B"},
        )
        # Multiple primary cells -> no extra complementary cell needed
        self.assertEqual(
            suppress_counts_1d({"A": 3, "B": 4, "C": 10}),
            {"A", "B"},
        )
        # Without total -> only primary cells suppressed
        self.assertEqual(
            suppress_counts_1d({"A": 3, "B": 10, "C": 12}, has_total=False),
            {"A"},
        )
        # Theme threshold k=10
        self.assertEqual(
            suppress_counts_1d({"T1": 8, "T2": 15, "T3": 20}, k=10),
            {"T1", "T2"},
        )
        # Zero count is < k
        self.assertEqual(
            suppress_counts_1d({"A": 0, "B": 10, "C": 20}),
            {"A", "B"},
        )
        # Multiple small cells whose sum < k must hide additional cells until sum >= k
        self.assertEqual(
            suppress_counts_1d({"A": 18, "B": 1, "C": 1}, k=5, has_total=True),
            {"A", "B", "C"},
        )
        self.assertEqual(
            suppress_counts_1d({"A": 18, "B": 1, "C": 1, "D": 6}, k=5, has_total=True),
            {"B", "C", "D"},
        )
        # Without total, multiple small cells summing < k do not need complementary hiding
        self.assertEqual(
            suppress_counts_1d({"A": 18, "B": 1, "C": 1}, k=5, has_total=False),
            {"B", "C"},
        )
        self.assertEqual(suppress_counts_1d({}), set())


class TestSuppressBandCounts(unittest.TestCase):
    def test_near_total_band_and_complementary(self) -> None:
        # n - c = 20 - 17 = 3 < 5 -> High also suppressed
        self.assertEqual(
            suppress_band_counts(20, {"High": 17, "Medium": 2, "Low": 1}),
            {"High", "Medium", "Low"},
        )
        # Exactly 1 hidden (Low=3) -> complementary hides Medium (7 < 10)
        self.assertEqual(
            suppress_band_counts(20, {"High": 10, "Medium": 7, "Low": 3}),
            {"Medium", "Low"},
        )
        # All bands >= 5 and n - c >= 5 -> nothing suppressed
        self.assertEqual(
            suppress_band_counts(20, {"High": 5, "Medium": 6, "Low": 9}),
            set(),
        )
        # Multiple small bands summing < k must hide next-smallest until sum >= k
        self.assertEqual(
            suppress_band_counts(20, {"B1": 1, "B2": 1, "B3": 6, "B4": 12}, k=5),
            {"B1", "B2", "B3"},
        )


class TestSuppressTable2D(unittest.TestCase):
    def test_fixed_point_convergence_on_2d_table(self) -> None:
        # Multi-step cascade across rows and columns
        matrix = {
            ("R1", "C1"): 2,  ("R1", "C2"): 10, ("R1", "C3"): 11,
            ("R2", "C1"): 20, ("R2", "C2"): 8,  ("R2", "C3"): 10,
            ("R3", "C1"): 10, ("R3", "C2"): 30, ("R3", "C3"): 40,
        }
        suppressed = suppress_table_2d(matrix, k=5)
        self.assertIn(("R1", "C1"), suppressed)

        rows = sorted({r for r, _ in matrix})
        cols = sorted({c for _, c in matrix})
        for r in rows:
            hidden_cols = [c for c in cols if (r, c) in suppressed]
            self.assertNotEqual(len(hidden_cols), 1, f"Row {r} leaked single hidden cell")
        for c in cols:
            hidden_rows = [r for r in rows if (r, c) in suppressed]
            self.assertNotEqual(len(hidden_rows), 1, f"Col {c} leaked single hidden cell")
        for cell, val in matrix.items():
            if val < 5:
                self.assertIn(cell, suppressed)

    def test_multiple_small_cells_summing_below_k_trigger_complement_and_cascade(self) -> None:
        # Row R1 = [1, 1, 18] has 2 small cells summing to 2 < 5 -> must also hide (R1, C3)
        # and cascade column complements to fixed point.
        matrix = {
            ("R1", "C1"): 1,  ("R1", "C2"): 1,  ("R1", "C3"): 18,
            ("R2", "C1"): 10, ("R2", "C2"): 12, ("R2", "C3"): 15,
            ("R3", "C1"): 10, ("R3", "C2"): 14, ("R3", "C3"): 20,
        }
        suppressed = suppress_table_2d(matrix, k=5)
        self.assertIn(("R1", "C1"), suppressed)
        self.assertIn(("R1", "C2"), suppressed)
        self.assertIn(("R1", "C3"), suppressed)

        rows = sorted({r for r, _ in matrix})
        cols = sorted({c for _, c in matrix})
        for r in rows:
            hidden_cols = [c for c in cols if (r, c) in suppressed]
            self.assertNotEqual(len(hidden_cols), 1)
            if hidden_cols:
                self.assertGreaterEqual(sum(matrix[(r, c)] for c in hidden_cols), 5)
        for c in cols:
            hidden_rows = [r for r in rows if (r, c) in suppressed]
            self.assertNotEqual(len(hidden_rows), 1)
            if hidden_rows:
                self.assertGreaterEqual(sum(matrix[(r, c)] for r in hidden_rows), 5)


class TestSuppressHierarchy(unittest.TestCase):
    def test_single_hidden_team_hides_sibling_within_division(self) -> None:
        data = {
            "DivA": {"Team1": 3, "Team2": 10, "Team3": 15},
            "DivB": {"Team4": 20, "Team5": 25},
        }
        sup_parents, sup_children = suppress_hierarchy(data, k=5)
        self.assertEqual(sup_parents, set())
        self.assertEqual(sup_children, {("DivA", "Team1"), ("DivA", "Team2")})

    def test_hidden_division_triggers_cross_level_complementary_suppression(self) -> None:
        # DivA total is 3 (<5). DivB total is 22 (complementary).
        # If DivB's teams (10, 12) were both shown, summing them recovers DivB=22
        # and OrgTotal(65) - DivC(40) - DivB(22) recovers DivA=3!
        data = {
            "DivA": {"TeamA1": 3},
            "DivB": {"TeamB1": 10, "TeamB2": 12},
            "DivC": {"TeamC1": 40},
        }
        sup_parents, sup_children = suppress_hierarchy(data, k=5, has_root_total=True)
        self.assertEqual(sup_parents, {"DivA", "DivB"})
        self.assertIn(("DivA", "TeamA1"), sup_children)
        # DivB must hide at least one child so DivB cannot be summed from children
        div_b_hidden = {t for p, t in sup_children if p == "DivB"}
        self.assertGreaterEqual(len(div_b_hidden), 1)
        # Total hidden teams under suppressed divisions must not be 1
        total_hidden_under_sup_parents = sum(
            1 for p, _ in sup_children if p in sup_parents
        )
        self.assertNotEqual(total_hidden_under_sup_parents, 1)

        # Verify shown-division invariant: no shown division has 1 hidden child
        for p, teams in data.items():
            if p not in sup_parents:
                hidden_in_p = [t for t in teams if (p, t) in sup_children]
                self.assertNotEqual(len(hidden_in_p), 1)

    def test_single_team_division_cascade(self) -> None:
        # DivA has 1 team of 3; DivB has 1 team of 15; DivC has 2 teams of 20, 25.
        data = {
            "DivA": {"TA": 3},
            "DivB": {"TB": 15},
            "DivC": {"TC1": 20, "TC2": 25},
        }
        sup_parents, sup_children = suppress_hierarchy(data, k=5, has_root_total=True)
        self.assertEqual(sup_parents, {"DivA", "DivB"})
        self.assertEqual(sup_children, {("DivA", "TA"), ("DivB", "TB")})

    def test_without_root_total_only_protects_child_to_parent(self) -> None:
        data = {
            "DivA": {"TA": 3},
            "DivB": {"TB1": 10, "TB2": 12},
            "DivC": {"TC": 40},
        }
        sup_parents, sup_children = suppress_hierarchy(data, k=5, has_root_total=False)
        self.assertEqual(sup_parents, {"DivA"})
        self.assertEqual(sup_children, {("DivA", "TA")})

    def test_multiple_small_teams_summing_below_k_hide_next_smallest_team(self) -> None:
        # D1=20, T1=18, T2=1, T3=1 -> hidden sum (2) < 5, so T1 must also be hidden.
        data = {
            "D1": {"T1": 18, "T2": 1, "T3": 1},
            "D2": {"T4": 10, "T5": 10},
        }
        sup_parents, sup_children = suppress_hierarchy(data, k=5, has_root_total=True)
        self.assertEqual(sup_parents, set())
        self.assertEqual(sup_children, {("D1", "T1"), ("D1", "T2"), ("D1", "T3")})

    def test_multiple_small_divisions_summing_below_k_hide_next_smallest_division(self) -> None:
        # Root=24, D1=2, D2=2, D3=20 -> hidden division sum (4) < 5, so D3 must also be hidden
        # along with its child T3 so neither D1+D2 nor D3 can be recovered.
        data = {
            "D1": {"T1": 2},
            "D2": {"T2": 2},
            "D3": {"T3": 20},
        }
        sup_parents, sup_children = suppress_hierarchy(data, k=5, has_root_total=True)
        self.assertEqual(sup_parents, {"D1", "D2", "D3"})
        self.assertEqual(sup_children, {("D1", "T1"), ("D2", "T2"), ("D3", "T3")})

        # With a 4th division D4=30, D3 is complementary and D4 stays shown (Root - D4 = 24 >= 5).
        data_with_d4 = {
            "D1": {"T1": 2},
            "D2": {"T2": 2},
            "D3": {"T3": 20},
            "D4": {"T4": 30},
        }
        sup_p4, sup_c4 = suppress_hierarchy(data_with_d4, k=5, has_root_total=True)
        self.assertEqual(sup_p4, {"D1", "D2", "D3"})
        self.assertNotIn("D4", sup_p4)
        self.assertIn(("D3", "T3"), sup_c4)
        self.assertNotIn(("D4", "T4"), sup_c4)


if __name__ == "__main__":
    unittest.main()
