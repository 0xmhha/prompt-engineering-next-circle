"""Unit tests for the rules in reference.py that the skill text must match."""

from __future__ import annotations

import datetime as dt
import unittest

import reference as ref


class NearestRankTest(unittest.TestCase):
    def test_positions(self) -> None:
        cases = [([1, 2, 3, 4], 0.25, 1), ([1, 2, 3, 4], 0.5, 2), ([1, 2, 3, 4, 5], 0.95, 5), ([4, 1, 3], 0.5, 3)]
        for values, p, want in cases:
            with self.subTest(values=values, p=p):
                self.assertEqual(ref.nearest_rank(values, p), want)

    def test_empty_raises(self) -> None:
        with self.assertRaises(ValueError):
            ref.nearest_rank([], 0.5)


class AxisScoreTest(unittest.TestCase):
    def test_scaling(self) -> None:
        cases = [(0, 2, 0.0), (1, 2, 50.0), (3, 2, 100.0), (1, 0, 0.0)]
        for raw, cap, want in cases:
            with self.subTest(raw=raw, cap=cap):
                self.assertEqual(ref.axis_score(raw, cap), want)


class RoundHalfUpTest(unittest.TestCase):
    def test_halves_go_up(self) -> None:
        cases = [(18.6, 19), (74.4, 74), (2.5, 3), (0.5, 1)]
        for value, want in cases:
            with self.subTest(value=value):
                self.assertEqual(ref.round_half_up(value), want)


class GradesTest(unittest.TestCase):
    def test_ties_break_by_seq_id(self) -> None:
        composites = {f"E{i:03d}": 50.0 for i in range(1, 11)}
        grades = ref.assign_grades(composites)
        self.assertEqual(grades["E001"], ref.GRADE_HIGH)
        self.assertEqual([grades[f"E{i:03d}"] for i in (2, 3, 4)], [ref.GRADE_MID] * 3)
        self.assertEqual(grades["E005"], ref.GRADE_LOW)

    def test_unjudged_gets_no_grade(self) -> None:
        grades = ref.assign_grades({"E001": None, "E002": 10.0})
        self.assertNotIn("E001", grades)


class TenureQuartileTest(unittest.TestCase):
    def test_inclusive_cuts(self) -> None:
        cuts = (1.0, 2.0, 3.0)
        cases = [(1.0, "Q1"), (1.5, "Q2"), (3.0, "Q3"), (3.1, "Q4")]
        for tenure, want in cases:
            with self.subTest(tenure=tenure):
                self.assertEqual(ref.tenure_quartile(tenure, cuts), want)


class RatingRawsTest(unittest.TestCase):
    def test_future_cycle_ignored_and_one_cycle_undecidable(self) -> None:
        cutoff = dt.date(2026, 4, 30)
        reviews = [
            {"employee_id": "x", "cycle_id": "H1", "final_rating": "A", "self_score": "5", "finalized_at": "2025-07-01"},
            {"employee_id": "x", "cycle_id": "H2", "final_rating": "C", "self_score": "4", "finalized_at": "2026-01-01"},
            {"employee_id": "x", "cycle_id": "H3", "final_rating": "D", "self_score": "1", "finalized_at": "2026-07-01"},
            {"employee_id": "y", "cycle_id": "H2", "final_rating": "B", "self_score": "2", "finalized_at": "2026-01-01"},
        ]
        drop, gap, latest = ref.rating_raws(reviews, cutoff)
        self.assertEqual(drop["x"], 2.0)
        self.assertEqual(gap["x"], 2.0)
        self.assertEqual(latest["x"], "C")
        self.assertNotIn("y", drop)
        self.assertEqual(gap["y"], 0.0)


class AbsenceWindowTest(unittest.TestCase):
    def test_twelve_months_ending_in_cutoff_month(self) -> None:
        cutoff = dt.date(2026, 4, 30)
        rows = [
            {"employee_id": "x", "pay_month": "2025-04", "absent_days": "9"},
            {"employee_id": "x", "pay_month": "2025-05", "absent_days": "1"},
            {"employee_id": "x", "pay_month": "2026-04", "absent_days": "2"},
            {"employee_id": "x", "pay_month": "2026-05", "absent_days": "9"},
        ]
        self.assertEqual(ref.absence_days(rows, cutoff), {"x": 3.0})

    def test_mid_month_cutoff_uses_twelve_months_before(self) -> None:
        rows = [{"employee_id": "x", "pay_month": month, "absent_days": days} for month, days in
                (("2025-03", "9"), ("2025-04", "1"), ("2026-03", "2"), ("2026-04", "9"))]
        for day in (dt.date(2026, 4, 15), dt.date(2026, 4, 29)):
            with self.subTest(day=day):
                self.assertEqual(ref.absence_days(rows, day), {"x": 3.0})
                self.assertEqual(ref.attendance_months(rows, day), {"x": 2})

    def test_attendance_months_counts_each_month_with_a_value_once(self) -> None:
        rows = [{"employee_id": eid, "pay_month": month, "absent_days": days} for eid, month, days in
                (("x", "2026-04", "0"), ("x", "2026-04", "0"), ("x", "2026-03", None), ("x", "2025-04", "1"), ("y", "2025-04", "1"))]
        self.assertEqual(ref.attendance_months(rows, dt.date(2026, 4, 30)), {"x": 1})


class BaseDateRecordsTest(unittest.TestCase):
    def test_records_dated_on_the_base_date_count(self) -> None:
        reviews = [
            {"employee_id": "x", "cycle_id": "H1", "final_rating": "A", "self_score": "4", "finalized_at": "2025-07-01"},
            {"employee_id": "x", "cycle_id": "H2", "final_rating": "C", "self_score": "4", "finalized_at": "2026-04-30"},
        ]
        self.assertEqual(ref.rating_raws(reviews, dt.date(2026, 4, 30))[0], {"x": 2.0})
        self.assertNotIn("x", ref.rating_raws(reviews, dt.date(2026, 4, 29))[0])


class ReferenceDateTest(unittest.TestCase):
    def test_mixed_as_of_raises(self) -> None:
        with self.assertRaises(ValueError):
            ref.reference_date([{"as_of": "2026-04-30"}, {"as_of": "2026-03-31"}])


class EvidenceTest(unittest.TestCase):
    def test_top_two_with_tie_in_axis_order(self) -> None:
        raw = {a: 1.0 for a in ref.AXES}
        scores = {ref.AXIS_RATING_DROP: 50.0, ref.AXIS_SELF_GAP: 0.0, ref.AXIS_TRAINING: 100.0, ref.AXIS_PROMOTION: None, ref.AXIS_ABSENCE: 100.0}
        self.assertEqual(ref.evidence_text(raw, scores), "교육 부족 1.0시간(100.0), 결근 1.0일(100.0)")

    def test_no_signal(self) -> None:
        scores = {a: 0.0 for a in ref.AXES}
        self.assertEqual(ref.evidence_text({a: 0.0 for a in ref.AXES}, scores), ref.NO_EVIDENCE)


class ActionAxesTest(unittest.TestCase):
    def test_counts_only_high_grade(self) -> None:
        def person(grade: str, scores: dict[str, float | None]) -> ref.Employee:
            full = {a: scores.get(a, 0.0) for a in ref.AXES}
            return ref.Employee("E001", "org", {a: 0.0 for a in ref.AXES}, full, 50.0, grade, "고", "Q1", "L1", "")
        people = [
            person("상", {ref.AXIS_ABSENCE: 100.0, ref.AXIS_TRAINING: 50.0}),
            person("상", {ref.AXIS_TRAINING: 80.0}),
            person("상", {ref.AXIS_SELF_GAP: 100.0, ref.AXIS_ABSENCE: 90.0}),
            person("중", {ref.AXIS_RATING_DROP: 100.0}),
        ]
        self.assertEqual(ref.action_axes(people), [(ref.AXIS_TRAINING, 2), (ref.AXIS_ABSENCE, 2)])


class TopAxesTest(unittest.TestCase):
    def test_only_above_company(self) -> None:
        company = {a: 20.0 for a in ref.AXES}
        org = {ref.AXIS_RATING_DROP: 25.0, ref.AXIS_SELF_GAP: 40.0, ref.AXIS_TRAINING: 10.0, ref.AXIS_PROMOTION: None, ref.AXIS_ABSENCE: 30.0}
        self.assertEqual(ref.top_axes(org, company), "자기평가 괴리, 결근")
        self.assertEqual(ref.top_axes({a: 0.0 for a in ref.AXES}, company), ref.NO_TOP_AXES)


class ScaleAnswerTest(unittest.TestCase):
    def test_scales(self) -> None:
        cases = [(1, "likert5", 0.0), (5, "likert5", 100.0), (3, "likert5", 50.0), (7, "nps0_10", 70.0)]
        for value, scale, want in cases:
            with self.subTest(value=value, scale=scale):
                self.assertEqual(ref.scale_answer(value, scale), want)

    def test_unknown_scale_raises(self) -> None:
        with self.assertRaises(ValueError):
            ref.scale_answer(1, "other")


if __name__ == "__main__":
    unittest.main()
