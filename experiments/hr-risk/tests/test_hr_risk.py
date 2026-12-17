"""Tests for hr_risk.py and xlsx_io.py. Standard library only.

Run: python3 -m unittest discover -s hr-risk/tests -v
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import hr_risk as hr  # noqa: E402
from xlsx_io import WorkbookError, WorkbookReader, column_letters, write_workbook  # noqa: E402

AS_OF = "46142"  # 2026-04-30
NEXT_AS_OF = "46173"  # 2026-05-31
HIRED_LONG_AGO = "42545"  # 2016-06-24
TEAM = "개발팀"
SMALL_TEAM = "소규모팀"
FORBIDDEN_IN_OUTPUT = ("홍길동", "E001", "employee_id", "name")


def employee_row(eid: str, team: str, as_of: str = AS_OF) -> list[str]:
    return [eid, as_of, "본부", team, "개발직", "정규직", "재직", HIRED_LONG_AGO, ""]


def sheets_for(as_of: str = AS_OF, late_for_e001: str = "9") -> dict[str, list[list[str]]]:
    """Seven employees: E001 scores high; E007 sits alone in a small team."""
    cols = {name: list(c) for name, c in hr.REQUIRED_COLUMNS.items()}
    ids = [f"E00{i}" for i in range(1, 8)]
    return {
        hr.SHEET_EMPLOYEES: [cols[hr.SHEET_EMPLOYEES]]
        + [employee_row(i, TEAM, as_of) for i in ids[:6]]
        + [employee_row(ids[6], SMALL_TEAM, as_of)],
        hr.SHEET_ATTENDANCE: [
            cols[hr.SHEET_ATTENDANCE],
            ["E001", "2026-04", late_for_e001, "1", "0"],
            ["E002", "2026-06", "9", "3", "0"],  # after both as-of dates: ignored
        ],
        hr.SHEET_REVIEWS: [
            cols[hr.SHEET_REVIEWS],
            ["E001", "2025-H1", "확정", "4", "A", "45858"],
            ["E001", "2025-H2", "확정", "5", "C", "46042"],
            ["E003", "2026-H1", "확정", "5", "D", "46223"],  # finalized after as-of: ignored
        ],
        hr.SHEET_PROMOTIONS: [cols[hr.SHEET_PROMOTIONS]],
        hr.SHEET_COMPENSATION: [cols[hr.SHEET_COMPENSATION]]
        + [[i, "46000", "", "5000", "4000", "6000"] for i in ids],
        hr.SHEET_TRAINING: [cols[hr.SHEET_TRAINING]] + [[i, "수료", "46100", "20"] for i in ids],
        # Present to prove the scorer never copies them into the output.
        "hr_employees": [["employee_id", "name", "sex", "birth_date"]]
        + [[i, "홍길동", "남", "32628"] for i in ids],
    }


class BaseCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.out_root = self.tmp / "out"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def book(self, sheets: dict[str, list[list[str]]], name: str = "book.xlsx") -> Path:
        path = self.tmp / name
        write_workbook(path, sheets)
        return path


class XlsxRoundTripTest(BaseCase):
    def test_written_workbook_reads_back(self) -> None:
        path = self.book({"시트": [["a", "b"], ["가", "1"], ["", "2"]]})
        with WorkbookReader(path) as reader:
            self.assertEqual(reader.rows("시트", ("a", "b")), [{"a": "가", "b": "1"}, {"a": "", "b": "2"}])

    def test_column_letters(self) -> None:
        for index, letters in [(0, "A"), (25, "Z"), (26, "AA"), (701, "ZZ"), (702, "AAA")]:
            with self.subTest(index):
                self.assertEqual(column_letters(index), letters)

    def test_missing_sheet_and_column(self) -> None:
        path = self.book({"시트": [["a"]]})
        with WorkbookReader(path) as reader:
            with self.assertRaises(WorkbookError):
                reader.rows("없음", ("a",))
            with self.assertRaises(WorkbookError):
                reader.rows("시트", ("b",))


class ScoringTest(unittest.TestCase):
    def test_evaluate_cases(self) -> None:
        cases = [
            ("nothing fires", hr.Signals(training_hours=20), []),
            ("late 7 fires both", hr.Signals(late_count=7, training_hours=20), [hr.Driver.LATE_WARN, hr.Driver.LATE_HIGH]),
            ("training rule skipped when not eligible", hr.Signals(training_eligible=False), []),
            ("rating drop and gap", hr.Signals(training_hours=20, ratings=[("2025-H1", 4, 4), ("2025-H2", 3, 4)]),
             [hr.Driver.RATING_DROP, hr.Driver.EXPECTATION_GAP]),
            ("very low pay fires both", hr.Signals(training_hours=20, compa_ratio=0.9),
             [hr.Driver.COMPA_LOW, hr.Driver.COMPA_VERY_LOW]),
        ]
        for name, signals, expected in cases:
            with self.subTest(name):
                self.assertEqual(hr.evaluate(signals), expected)

    def test_calibrate_cases(self) -> None:
        as_of = date(2026, 4, 30)
        cases = [
            ("ten distinct", {str(i): i for i in range(10)}, (8, 5)),
            ("all zero", {"a": 0, "b": 0}, (None, None)),
            ("few positive scores still reach 상", {"a": 5, **{str(i): 0 for i in range(6)}}, (1, None)),
            ("empty", {}, (None, None)),
        ]
        for name, scores, (high, medium) in cases:
            with self.subTest(name):
                c = hr.calibrate(scores, as_of)
                self.assertEqual((c.high_min_score, c.medium_min_score), (high, medium))

    def test_tier_of_uses_fixed_cutoffs(self) -> None:
        c = hr.Calibration(hr.SCORECARD_VERSION, "2026-04-30", 5, 3)
        self.assertEqual([hr.tier_of(s, c).value for s in (6, 5, 4, 3, 2, 0)], ["상", "상", "중", "중", "하", "하"])

    def test_team_tier_cases(self) -> None:
        cases = [
            ("small team hidden", 3, 4, 0.2, None),
            ("high share with 2 people", 3, 8, 0.2, hr.Tier.HIGH),
            ("high share but 1 person", 1, 5, 0.1, hr.Tier.MEDIUM),
            ("low share", 0, 10, 0.2, hr.Tier.LOW),
        ]
        for name, high, size, company, expected in cases:
            with self.subTest(name):
                self.assertEqual(hr.team_tier(high, size, company), expected)


class RunTest(BaseCase):
    def test_records_after_as_of_change_nothing(self) -> None:
        summary = hr.run(self.book(sheets_for()), self.out_root)
        counts = summary["data_quality"]["counts"]
        self.assertEqual(counts["attendance_rows_after_as_of"], 1)
        self.assertEqual(counts["reviews_finalized_after_as_of"], 1)
        drivers = summary["drivers_by_tier"]
        self.assertNotIn("평가 등급 하락", drivers["하"])  # E003's late D rating was not seen

    def test_no_names_or_ids_in_output_files(self) -> None:
        summary = hr.run(self.book(sheets_for()), self.out_root)
        report = Path(summary["files"]["report"])
        with WorkbookReader(report) as reader:
            individual = reader.rows("개인별", ("번호", "팀", "구간", "위험 판단 근거"))
        text = Path(summary["files"]["summary"]).read_text(encoding="utf-8")
        cells = " ".join(v for row in individual for v in row.values())
        for token in FORBIDDEN_IN_OUTPUT:
            with self.subTest(token):
                self.assertNotIn(token, cells)
                self.assertNotIn(f'"{token}"', text)
        self.assertTrue(all(row["번호"].startswith("R") for row in individual))

    def test_small_team_is_masked_in_individual_table(self) -> None:
        summary = hr.run(self.book(sheets_for()), self.out_root)
        with WorkbookReader(Path(summary["files"]["report"])) as reader:
            teams = {r["팀"] for r in reader.rows("개인별", ("팀",))}
        self.assertNotIn(SMALL_TEAM, teams)
        self.assertIn(TEAM, teams)

    def test_calibration_is_saved_once_and_reused(self) -> None:
        first = hr.run(self.book(sheets_for()), self.out_root)
        self.assertTrue(first["calibration"]["created_in_this_run"])
        second = hr.run(self.book(sheets_for(as_of=NEXT_AS_OF, late_for_e001="0"), "may.xlsx"), self.out_root)
        self.assertFalse(second["calibration"]["created_in_this_run"])
        self.assertEqual(second["calibration"]["calibrated_as_of"], "2026-04-30")
        self.assertEqual(second["previous"]["as_of"], "2026-04-30")
        self.assertIn("지난 분석(2026-04-30)", second["three_line_summary"][0])

    def test_recalibrate_replaces_saved_cutoffs(self) -> None:
        hr.run(self.book(sheets_for()), self.out_root)
        again = hr.run(self.book(sheets_for(as_of=NEXT_AS_OF), "may.xlsx"), self.out_root, recalibrate=True)
        self.assertTrue(again["calibration"]["created_in_this_run"])
        self.assertEqual(again["calibration"]["calibrated_as_of"], "2026-05-31")

    def test_three_line_summary_has_three_lines(self) -> None:
        summary = hr.run(self.book(sheets_for()), self.out_root)
        self.assertEqual(len(summary["three_line_summary"]), 3)

    def test_without_labels_validation_is_skipped(self) -> None:
        summary = hr.run(self.book(sheets_for()), self.out_root)
        self.assertIsNone(summary["validation"])

    def test_missing_column_is_input_error(self) -> None:
        sheets = sheets_for()
        sheets[hr.SHEET_ATTENDANCE] = [["employee_id", "pay_month"]]
        with contextlib.redirect_stderr(io.StringIO()):
            code = hr.main([str(self.book(sheets)), "--out-root", str(self.out_root)])
        self.assertEqual(code, hr.EXIT_INPUT_ERROR)

    def test_cli_prints_summary(self) -> None:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = hr.main([str(self.book(sheets_for())), "--out-root", str(self.out_root)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout.getvalue())["employees"], 7)


if __name__ == "__main__":
    unittest.main()
