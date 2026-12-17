"""Tests for score_risk.py. Standard library only: python3 -m unittest discover -s tests."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "hr-risk" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import score_risk as sr  # noqa: E402

AS_OF_SERIAL = "46142"  # 2026-04-30
HIRED_LONG_AGO = "42545"  # 2016-06-24


def _sheet_xml(rows: Sequence[Sequence[str]]) -> str:
    def col(i: int) -> str:
        return chr(ord("A") + i)

    body = "".join(
        f'<row r="{r + 1}">'
        + "".join(
            f'<c r="{col(c)}{r + 1}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
            for c, v in enumerate(row)
        )
        + "</row>"
        for r, row in enumerate(rows)
    )
    return (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{body}</sheetData></worksheet>"
    )


def write_workbook(path: Path, sheets: Mapping[str, Sequence[Sequence[str]]]) -> None:
    """Write a minimal .xlsx with inline strings, enough for score_risk.Workbook."""
    names = list(sheets)
    sheet_entries = "".join(
        f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names)
    )
    rel_entries = "".join(
        f'<Relationship Id="rId{i + 1}" Target="worksheets/sheet{i + 1}.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
        for i in range(len(names))
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{sheet_entries}</sheets></workbook>",
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rel_entries}</Relationships>',
        )
        for i, name in enumerate(names):
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", _sheet_xml(sheets[name]))


def minimal_sheets() -> dict[str, list[list[str]]]:
    """One employee whose only post-as-of records would change the score if read."""
    header = {name: list(cols) for name, cols in sr.REQUIRED_COLUMNS.items()}
    return {
        sr.SHEET_EMPLOYEES: [
            header[sr.SHEET_EMPLOYEES],
            ["E1", AS_OF_SERIAL, "본부", "팀", "개발직", "2", "정규직", "재직", HIRED_LONG_AGO],
        ],
        sr.SHEET_ATTENDANCE: [
            header[sr.SHEET_ATTENDANCE],
            ["E1", "2026-04", "1", "0"],
            ["E1", "2026-05", "9", "3"],  # after as-of: must be ignored
        ],
        sr.SHEET_REVIEWS: [
            header[sr.SHEET_REVIEWS],
            ["E1", "2025-H2", "확정", "4", "A", "46042"],
            ["E1", "2026-H1", "확정", "5", "C", "46223"],  # finalized after as-of: must be ignored
        ],
        sr.SHEET_PROMOTIONS: [header[sr.SHEET_PROMOTIONS]],
        sr.SHEET_COMPENSATION: [
            header[sr.SHEET_COMPENSATION],
            ["E1", "46000", "", "5000", "4000", "6000"],
        ],
        sr.SHEET_TRAINING: [
            header[sr.SHEET_TRAINING],
            ["E1", "수료", "46100", "20"],
        ],
    }


class AssignTiersTest(unittest.TestCase):
    def test_cases(self) -> None:
        cases = [
            ("empty", {}, {}),
            ("all zero stays low", {"a": 0, "b": 0, "c": 0}, {"a": "하", "b": "하", "c": "하"}),
            (
                "ten distinct scores split 2/3/5",
                {str(i): i for i in range(10)},
                {**{str(i): "하" for i in range(5)}, "5": "중", "6": "중", "7": "중", "8": "상", "9": "상"},
            ),
            (
                "boundary tie goes to higher tier",
                {"a": 3, "b": 3, "c": 3, "d": 1, "e": 0},
                {"a": "상", "b": "상", "c": "상", "d": "하", "e": "하"},
            ),
        ]
        for name, scores, expected in cases:
            with self.subTest(name):
                tiers, _ = sr.assign_tiers(scores)
                self.assertEqual({k: t.value for k, t in tiers.items()}, expected)

    def test_cutoffs_report_lowest_score_per_tier(self) -> None:
        _, cutoffs = sr.assign_tiers({str(i): i for i in range(10)})
        self.assertEqual(cutoffs, sr.TierCutoffs(high_min_score=8, medium_min_score=5))


class EvaluateTest(unittest.TestCase):
    def test_cases(self) -> None:
        cases = [
            ("no signals", sr.Signals(training_hours=20), []),
            ("late 7 fires both late rules", sr.Signals(late_count=7, training_hours=20),
             [sr.Driver.LATE_WARN, sr.Driver.LATE_HIGH]),
            ("low training only when eligible", sr.Signals(training_hours=0, training_eligible=False), []),
            ("low training", sr.Signals(training_hours=8), [sr.Driver.LOW_TRAINING]),
            ("rating drop and gap", sr.Signals(training_hours=20, ratings=[("2025-H1", 4, 4), ("2025-H2", 3, 4)]),
             [sr.Driver.RATING_DROP, sr.Driver.EXPECTATION_GAP]),
            ("very low compa fires both", sr.Signals(training_hours=20, compa_ratio=0.9),
             [sr.Driver.COMPA_LOW, sr.Driver.COMPA_VERY_LOW]),
            ("stale pay", sr.Signals(training_hours=20, months_since_pay_change=12), [sr.Driver.PAY_STALE]),
        ]
        for name, signals, expected in cases:
            with self.subTest(name):
                self.assertEqual(sr.evaluate(signals), expected)


class ParseTest(unittest.TestCase):
    def test_parse_date(self) -> None:
        self.assertEqual(sr.parse_date(AS_OF_SERIAL), date(2026, 4, 30))
        self.assertEqual(sr.parse_date("2026-04-30"), date(2026, 4, 30))
        self.assertIsNone(sr.parse_date(""))
        with self.assertRaises(sr.WorkbookError):
            sr.parse_date("not a date")

    def test_months_back(self) -> None:
        self.assertEqual(sr.months_back(date(2026, 4, 30), 11), "2025-05")
        self.assertEqual(sr.months_back(date(2026, 1, 15), 1), "2025-12")


class RunTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_ignores_records_after_as_of(self) -> None:
        book = self.tmp / "book.xlsx"
        write_workbook(book, minimal_sheets())
        summary = sr.run(book, self.tmp / "out")
        self.assertEqual(summary["as_of"], "2026-04-30")
        self.assertEqual(summary["data_quality"]["counts"]["attendance_rows_after_as_of"], 1)
        self.assertEqual(summary["data_quality"]["counts"]["reviews_finalized_after_as_of"], 1)
        # Only the 2026-04 month counts: 1 late, 0 absent; the 2026-H1 rating drop is unseen.
        self.assertEqual(summary["drivers_by_tier"], {"상": {}, "중": {}, "하": {}})
        self.assertEqual(summary["tiers"], {"상": 0, "중": 0, "하": 1})

    def test_small_group_is_suppressed(self) -> None:
        book = self.tmp / "book.xlsx"
        write_workbook(book, minimal_sheets())
        summary = sr.run(book, self.tmp / "out")
        self.assertEqual(summary["by_org_unit"], [{"group": "팀", "n": f"<{sr.MIN_GROUP_SIZE}", "suppressed": True}])

    def test_individual_file_has_no_name_column(self) -> None:
        book = self.tmp / "book.xlsx"
        write_workbook(book, minimal_sheets())
        sr.run(book, self.tmp / "out")
        header = (self.tmp / "out" / sr.INDIVIDUAL_FILE).read_text(encoding="utf-8-sig").splitlines()[0]
        self.assertNotIn("name", header.split(","))

    def test_missing_column_exits_with_input_error(self) -> None:
        sheets = minimal_sheets()
        sheets[sr.SHEET_ATTENDANCE] = [["employee_id", "pay_month"]]
        book = self.tmp / "book.xlsx"
        write_workbook(book, sheets)
        with contextlib.redirect_stderr(io.StringIO()):
            code = sr.main([str(book), "--out", str(self.tmp / "out")])
        self.assertEqual(code, sr.EXIT_INPUT_ERROR)

    def test_cli_prints_summary_json(self) -> None:
        book = self.tmp / "book.xlsx"
        write_workbook(book, minimal_sheets())
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = sr.main([str(book), "--out", str(self.tmp / "out")])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout.getvalue())["employees"], 1)

    def test_missing_file_is_input_error(self) -> None:
        with self.assertRaises(sr.WorkbookError):
            sr.run(self.tmp / "absent.xlsx", self.tmp / "out")


if __name__ == "__main__":
    unittest.main()
