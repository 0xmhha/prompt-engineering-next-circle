"""Tests for the hr-risk scripts. Run from the plugin folder:

    python3 -B -m unittest discover -s tests

Small workbooks are built in code. The fixture test runs only when the synthetic
fixture is present (evals/fixtures/synthetic/, or the path in HR_RISK_FIXTURE).
"""

import contextlib
import io
import json
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "skills" / "analyze-hr-attrition-risk" / "scripts"))

import check  # noqa: E402
import output  # noqa: E402
import hr_risk  # noqa: E402
import reference_date  # noqa: E402
import rules  # noqa: E402
from dataset import (  # noqa: E402
    Attendance,
    Dataset,
    Employee,
    YearMonth,
    check_guard,
    cutoff_month,
    full_months,
    load_dataset,
)
from errors import ExitCode, GuardTripped  # noqa: E402
from features import EmployeeFeatures, monthly_overtime  # noqa: E402
from rules import Factor, Grade  # noqa: E402
from scoring import SMALL_TEAMS_ALL, SMALL_TEAMS_SUFFIX, EmployeeResult, score_population  # noqa: E402
from xlsx_io import iter_cells, read_workbook, write_workbook  # noqa: E402

REFERENCE = date(2026, 4, 30)
FIXTURE = Path(os.environ.get("HR_RISK_FIXTURE", PLUGIN / "evals" / "fixtures" / "synthetic" / "hr_fixture_2026-04-30.xlsx"))
NAMES = ("김민서", "이도윤", "박서준", "최하은", "정지호", "강예린", "조시우", "윤채원", "장민재", "임수아", "한지안", "오세린")


def _employee_id(index: int) -> str:
    return f"{2101000 + index}"


def build_workbook(
    path: Path,
    *,
    drop: tuple[str, ...] = (),
    late_rows: bool = True,
    extra_employee_columns: dict[str, str] | None = None,
) -> None:
    """Write a 12-person workbook in two teams with nine months of attendance.

    With late_rows, rows dated after the reference date are added as traps:
    huge overtime in May, a review finalized in July, a promotion in June.
    """
    extra = extra_employee_columns or {}
    employees = [["employee_id", "name", "division_name", "org_unit_name", "hire_date", "as_of", *extra]]
    attendance = [["employee_id", "pay_month", "overtime_hours", "sick_days"]]
    reviews = [["employee_id", "cycle_id", "final_rating", "finalized_at", "status"]]
    actions = [["employee_id", "effective_date", "action_type"]]
    labels = [["employee_id", "left", "left_any_90d"]]
    for index in range(12):
        employee_id = _employee_id(index)
        team = "알파팀" if index < 6 else "베타팀"
        hire = "2025-06-01" if index % 3 == 0 else "2020-01-15"
        employees.append([employee_id, NAMES[index], "제품본부", team, hire, "2026-04-30", *extra.values()])
        for offset in range(9):
            month = YearMonth(2026, 4).shift(-offset)
            hours = 25.0 if (index < 3 and offset < 3) else 5.0
            attendance.append([employee_id, str(month), hours, 0])
        reviews.append([employee_id, "2025-H1", "A", "2025-07-15", "확정"])
        reviews.append([employee_id, "2025-H2", "C" if index < 4 else "A", "2026-01-20", "확정"])
        actions.append([employee_id, hire, "입사"])
        labels.append([employee_id, 1 if index in (0, 1, 7) else 0, 1 if index in (0, 1, 7, 9) else 0])
        if late_rows:
            attendance.append([employee_id, "2026-05", 200.0, 0])
            reviews.append([employee_id, "2026-H1", "D", "2026-07-20", "확정"])
            actions.append([employee_id, "2026-06-01", "승진"])
    sheets = [
        ("개요", [["설명"], ["합성 테스트 데이터"]]),
        ("v_employees_current", employees),
        ("hr_employees", [["employee_id", "name", "sex"], [_employee_id(0), NAMES[0], "F"]]),
        ("v_attendance_monthly", attendance),
        ("hr_performance_reviews", reviews),
        ("hr_personnel_actions", actions),
        ("hr_survey_answers", [["response_id", "answer"], ["1", "만족"]]),
        ("퇴사라벨", labels),
    ]
    write_workbook(path, [(name, rows) for name, rows in sheets if name not in drop])


# Tests run as a released plugin (no version in names) unless a test says otherwise.
RELEASED = "1.0.0"
ANALYSIS = "analysis_2026-04-30.json"
WORKBOOK = "hr_attrition_risk_2026-04-30.xlsx"
SUMMARY = "summary_2026-04-30.md"


def run_cli(*argv: str, seed: int = 7, version: str | None = RELEASED) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = hr_risk.main(list(argv), today=lambda: date(2026, 5, 4), rng=random.Random(seed), version=lambda: version)
    return code, out.getvalue(), err.getvalue()


class TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.workbook = self.tmp / "hr.xlsx"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def analyze(self, workbook: Path | None = None, out: str = "out", *extra: str, seed: int = 7) -> tuple[int, str, str]:
        return run_cli(
            "analyze", "--input", str(workbook or self.workbook), "--reference-date", "2026-04-30",
            "--out", str(self.tmp / out), *extra, seed=seed,
        )  # fmt: skip

    def run_folder(self, out: str = "out") -> Path:
        return self.tmp / out / "2026-04-30"

    def analysis(self, out: str = "out") -> dict:
        return json.loads((self.run_folder(out) / "result" / ANALYSIS).read_text(encoding="utf-8"))


class DatesTest(unittest.TestCase):
    def test_full_months(self) -> None:
        cases = [
            (date(2024, 4, 30), date(2026, 4, 30), 24),
            (date(2024, 5, 1), date(2026, 4, 30), 23),
            (date(2026, 1, 31), date(2026, 2, 28), 0),
            (date(2026, 4, 30), date(2026, 4, 30), 0),
        ]
        for start, end, expected in cases:
            with self.subTest(start=start, end=end):
                self.assertEqual(full_months(start, end), expected)

    def test_cutoff_month(self) -> None:
        cases = [(date(2026, 4, 30), YearMonth(2026, 4)), (date(2026, 4, 15), YearMonth(2026, 3))]
        for reference, expected in cases:
            with self.subTest(reference=reference):
                self.assertEqual(cutoff_month(reference), expected)

    def test_default_reference_date_is_last_day_of_previous_month(self) -> None:
        self.assertEqual(reference_date.last_day_of_previous_month(date(2026, 3, 2)), date(2026, 2, 28))


class ReferenceDateTest(TempDirTest):
    """Order: argument, file name, single as_of, last day of the previous month; as_of must agree."""

    def test_dates_in_file_name(self) -> None:
        cases = {
            "hr_fixture_2026-04-30.xlsx": {date(2026, 4, 30)},
            "인사데이터_20260430.xlsx": {date(2026, 4, 30)},
            "퇴직위험_202604.xlsx": {date(2026, 4, 30)},
            "hr_2024-02.xlsx": {date(2024, 2, 29)},
            "hr_202604_2026-05-31.xlsx": {date(2026, 4, 30), date(2026, 5, 31)},
            "hr_v2_final.xlsx": set(),
            "hr_123456.xlsx": set(),
            "hr_2026-13-01.xlsx": set(),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(reference_date.dates_in_file_name(name), expected)

    def test_resolve_order(self) -> None:
        today = date(2026, 12, 10)
        as_of = {date(2026, 4, 30)}
        cases = [
            (date(2026, 3, 31), "hr_2026-04-30.xlsx", as_of, date(2026, 3, 31), reference_date.DateSource.ARGUMENT),
            (None, "hr_2026-04-30.xlsx", set(), date(2026, 4, 30), reference_date.DateSource.FILE_NAME),
            (None, "hr.xlsx", as_of, date(2026, 4, 30), reference_date.DateSource.AS_OF),
            (None, "hr.xlsx", {date(2026, 4, 30), date(2026, 3, 31)}, date(2026, 11, 30), reference_date.DateSource.DEFAULT),
            (None, "hr.xlsx", set(), date(2026, 11, 30), reference_date.DateSource.DEFAULT),
        ]
        for given, name, dates, expected, source in cases:
            with self.subTest(given=given, name=name):
                choice = reference_date.resolve(given, name, dates, today)
                self.assertEqual((choice.value, choice.source), (expected, source))

    def test_two_dates_in_file_name_exits_2(self) -> None:
        workbook = self.tmp / "hr_202603_202604.xlsx"
        build_workbook(workbook)
        code, _, err = run_cli("analyze", "--input", str(workbook), "--out", str(self.tmp / "out"))
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("more than one date", err)

    def test_no_date_given_uses_file_name_and_says_so(self) -> None:
        workbook = self.tmp / "hr_2026-04-30.xlsx"
        build_workbook(workbook)
        code, out, err = run_cli("analyze", "--input", str(workbook), "--out", str(self.tmp / "out"))
        self.assertEqual(code, ExitCode.OK, err)
        self.assertIn("Reference date: 2026-04-30 (from the input file name)", out)
        self.assertTrue(self.run_folder().is_dir())

    def test_existing_run_folder_still_reports_the_date_and_source(self) -> None:
        workbook = self.tmp / "hr_2026-04-30.xlsx"
        build_workbook(workbook)
        run_cli("analyze", "--input", str(workbook), "--out", str(self.tmp / "out"))
        code, out, err = run_cli("analyze", "--input", str(workbook), "--out", str(self.tmp / "out"))
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("already exists", err)
        self.assertIn("Reference date: 2026-04-30 (from the input file name)", out)

    def test_no_date_anywhere_but_as_of_uses_as_of(self) -> None:
        build_workbook(self.workbook)
        code, out, err = run_cli("analyze", "--input", str(self.workbook), "--out", str(self.tmp / "out"))
        self.assertEqual(code, ExitCode.OK, err)
        self.assertIn("(from as_of in v_employees_current)", out)

    def test_date_that_differs_from_as_of_exits_2_before_writing(self) -> None:
        build_workbook(self.workbook)
        code, _, err = run_cli(
            "analyze", "--input", str(self.workbook), "--reference-date", "2026-11-30", "--out", str(self.tmp / "out"),
        )  # fmt: skip
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("differs from as_of 2026-04-30", err)
        self.assertIn("--allow-as-of-mismatch", err)
        self.assertFalse((self.tmp / "out").exists())

    def test_file_name_that_differs_from_as_of_exits_2(self) -> None:
        workbook = self.tmp / "hr_202605.xlsx"
        build_workbook(workbook)
        code, _, err = run_cli("analyze", "--input", str(workbook), "--out", str(self.tmp / "out"))
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("2026-05-31 (from the input file name) differs from as_of 2026-04-30", err)

    def test_allowed_mismatch_runs_and_keeps_the_warning(self) -> None:
        build_workbook(self.workbook)
        code, _, err = run_cli(
            "analyze", "--input", str(self.workbook), "--reference-date", "2026-03-31", "--out", str(self.tmp / "out"),
            "--allow-as-of-mismatch",
        )  # fmt: skip
        self.assertEqual(code, ExitCode.OK, err)
        analysis = json.loads((self.tmp / "out" / "2026-03-31" / "result" / "analysis_2026-03-31.json").read_text(encoding="utf-8"))
        self.assertTrue(any("as_of" in warning for warning in analysis["data_quality"]["warnings"]))


class InputContractTest(TempDirTest):
    def test_missing_sheet_exits_2_and_names_it(self) -> None:
        build_workbook(self.workbook, drop=("hr_performance_reviews",))
        code, _, err = self.analyze()
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("Sheet 'hr_performance_reviews' not found.", err)
        self.assertFalse(self.run_folder().exists())

    def test_missing_column_exits_2_and_lists_columns(self) -> None:
        build_workbook(self.workbook)
        sheets = read_workbook(self.workbook)
        rewritten = []
        for name, sheet in sheets.items():
            rows = [list(sheet.header), *map(list, sheet.rows)]
            if name == "hr_performance_reviews":
                keep = [i for i, column in enumerate(sheet.header) if column != "finalized_at"]
                rows = [[row[i] for i in keep] for row in rows]
            rewritten.append((name, rows))
        write_workbook(self.workbook, rewritten)
        code, _, err = self.analyze()
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("Column 'finalized_at' missing in sheet 'hr_performance_reviews'. Columns present:", err)

    def test_error_messages_never_print_identifiers(self) -> None:
        build_workbook(self.workbook, drop=("v_attendance_monthly",))
        _, out, err = self.analyze()
        for index in range(12):
            self.assertNotIn(_employee_id(index), out + err)
            self.assertNotIn(NAMES[index], out + err)

    def test_existing_run_folder_needs_overwrite(self) -> None:
        build_workbook(self.workbook)
        self.assertEqual(self.analyze()[0], ExitCode.OK)
        code, _, err = self.analyze()
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("--overwrite", err)
        self.assertEqual(self.analyze(None, "out", "--overwrite")[0], ExitCode.OK)

    def test_development_version_names_folder_and_files(self) -> None:
        build_workbook(self.workbook)
        code, out, _ = run_cli(
            "analyze", "--input", str(self.workbook), "--reference-date", "2026-04-30", "--out", str(self.tmp / "dev"),
            version="0.3.5",
        )  # fmt: skip
        self.assertEqual(code, ExitCode.OK)
        result = self.tmp / "dev" / "2026-04-30_v0.3.5" / "result"
        self.assertTrue((result / "analysis_2026-04-30_v0.3.5.json").is_file())
        self.assertTrue((result / "hr_attrition_risk_2026-04-30_v0.3.5.xlsx").is_file())
        self.assertIn("analysis_2026-04-30_v0.3.5.json", out)

    def dev_run(self, *extra: str) -> tuple[int, str, str]:
        return run_cli(
            "analyze", "--input", str(self.workbook), "--reference-date", "2026-04-30", "--out", str(self.tmp / "dev"),
            *extra, version="0.3.5",
        )  # fmt: skip

    def test_development_rerun_keeps_earlier_runs(self) -> None:
        build_workbook(self.workbook)
        self.assertEqual(self.dev_run()[0], ExitCode.OK)
        marker = self.tmp / "dev" / "2026-04-30_v0.3.5" / "result" / "marker.txt"
        marker.write_text("first run", encoding="utf-8")
        for _ in range(2):
            code, out, err = self.dev_run()
            self.assertEqual(code, ExitCode.OK, err)
        folders = sorted(p.name for p in (self.tmp / "dev").iterdir())
        self.assertEqual(folders, ["2026-04-30_v0.3.5", "2026-04-30_v0.3.5-r2", "2026-04-30_v0.3.5-r3"])
        self.assertTrue(marker.is_file())
        result = self.tmp / "dev" / "2026-04-30_v0.3.5-r2" / "result"
        self.assertTrue((result / "analysis_2026-04-30_v0.3.5-r2.json").is_file())
        self.assertTrue((result / "hr_attrition_risk_2026-04-30_v0.3.5-r2.xlsx").is_file())
        self.assertIn("this run is 2026-04-30_v0.3.5-r3", out)

    def test_development_repeat_numbers_are_never_reused(self) -> None:
        build_workbook(self.workbook)
        for _ in range(3):
            self.assertEqual(self.dev_run()[0], ExitCode.OK)
        shutil.rmtree(self.tmp / "dev" / "2026-04-30_v0.3.5-r2")
        self.assertEqual(self.dev_run()[0], ExitCode.OK)
        self.assertTrue((self.tmp / "dev" / "2026-04-30_v0.3.5-r4").is_dir())
        self.assertFalse((self.tmp / "dev" / "2026-04-30_v0.3.5-r2").exists())

    def test_development_overwrite_replaces_the_first_run_only(self) -> None:
        build_workbook(self.workbook)
        self.assertEqual(self.dev_run()[0], ExitCode.OK)
        marker = self.tmp / "dev" / "2026-04-30_v0.3.5" / "result" / "marker.txt"
        marker.write_text("first run", encoding="utf-8")
        self.assertEqual(self.dev_run("--overwrite")[0], ExitCode.OK)
        self.assertFalse(marker.exists())
        self.assertEqual([p.name for p in (self.tmp / "dev").iterdir()], ["2026-04-30_v0.3.5"])

    def test_run_names_round_trip_with_repeat(self) -> None:
        for name in ("analysis_2026-04-30.json", "analysis_2026-04-30_v0.3.5.json", "analysis_2026-04-30_v0.3.5-r2.json"):
            with self.subTest(name=name):
                names = output.RunNames.from_analysis_file(name)
                self.assertEqual(names.analysis, name)
        repeat = output.RunNames(date(2026, 4, 30), "_v0.3.5", 2)
        self.assertEqual(repeat.summary, "summary_2026-04-30_v0.3.5-r2.md")

    def test_version_tag_only_below_one(self) -> None:
        cases = {"0.3.5": "_v0.3.5", "0.10.0": "_v0.10.0", "1.0.0": "", "2.1.0": "", None: ""}
        for version, expected in cases.items():
            with self.subTest(version=version):
                self.assertEqual(output.version_tag(version), expected)

    def test_output_inside_a_plugin_is_rejected_before_reading(self) -> None:
        plugin = self.tmp / "plugin"
        (plugin / ".claude-plugin").mkdir(parents=True)
        (plugin / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
        build_workbook(self.workbook)
        code, _, err = self.analyze(None, "plugin/out/hr-risk")
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("inside the plugin folder", err)
        self.assertFalse((plugin / "out").exists())

    def test_protected_and_leave_columns_never_change_scores(self) -> None:
        build_workbook(self.workbook)
        self.analyze(out="plain")
        with_status = self.tmp / "with_status.xlsx"
        build_workbook(with_status, extra_employee_columns={"employment_status": "휴직", "age": "52", "gender": "F"})
        self.analyze(with_status, "status")
        plain, status = self.analysis("plain"), self.analysis("status")
        self.assertEqual(plain["grades"], status["grades"])
        self.assertEqual(plain["factors"], status["factors"])
        protected = status["data_quality"]["protected_present_not_used"]
        self.assertIn("v_employees_current.employment_status", protected)
        self.assertIn("v_employees_current.age", protected)
        self.assertIn("hr_employees", status["data_quality"]["sheets_refused"])
        self.assertIn("hr_survey_answers", status["data_quality"]["sheets_refused"])

    def test_rows_after_reference_date_are_cut(self) -> None:
        build_workbook(self.workbook, late_rows=False)
        self.analyze(out="clean")
        trapped = self.tmp / "trapped.xlsx"
        build_workbook(trapped, late_rows=True)
        self.analyze(trapped, "trapped")
        clean, trapped_analysis = self.analysis("clean"), self.analysis("trapped")
        self.assertEqual(clean["feature_distribution"], trapped_analysis["feature_distribution"])
        self.assertEqual(clean["grades"], trapped_analysis["grades"])
        self.assertEqual(
            trapped_analysis["data_quality"]["rows_cut"],
            {"v_employees_current": 0, "v_attendance_monthly": 12, "hr_performance_reviews": 12,
             "hr_personnel_actions": 12, "퇴사라벨": 0},
        )  # fmt: skip

    def test_guard_trips_on_late_feature_input(self) -> None:
        dataset = Dataset(
            reference_date=REFERENCE,
            cutoff_month=YearMonth(2026, 4),
            employees=(Employee("E1", "본부", "팀", date(2020, 1, 1)),),
            attendance=(Attendance("E1", YearMonth(2026, 5), 1.0),),
            reviews=(),
            actions=(),
            labels=None,
            factors_off={},
        )
        with self.assertRaises(GuardTripped):
            check_guard(dataset)


def _features(employee_id: str, *, score: int) -> EmployeeFeatures:
    """Features that give exactly 6, 5, or 0 points under the current rules."""
    high_ot = rules.OT_SUSTAINED_HOURS + 5
    hot = score >= 5
    return EmployeeFeatures(
        employee_id=employee_id,
        last_ot_mean=high_ot if hot else 1.0,
        base_ot_mean=1.0,
        ot_increase=high_ot - 1.0 if hot else 0.0,
        rating_change=-1 if hot else 0,
        tenure_months=rules.EARLY_TENURE_MONTHS + 12,
        months_since_promotion=rules.PROMOTION_GAP_MONTHS + 1 if score == 6 else 1,
    )


def _dataset(employees: list[Employee]) -> Dataset:
    return Dataset(REFERENCE, YearMonth(2026, 4), tuple(employees), (), (), (), None, {Factor.MANAGER_CHANGE: "없음"})


class ScoringTest(unittest.TestCase):
    def test_cap_moves_whole_score_levels(self) -> None:
        employees = [Employee(f"E{i}", "본부", "팀", date(2020, 1, 1)) for i in range(30)]
        scores = [6, 6, 5, 5, 5] + [0] * 25
        features = {e.employee_id: _features(e.employee_id, score=s) for e, s in zip(employees, scores, strict=True)}
        result = score_population(_dataset(employees), features)
        by_id = {r.employee_id: r for r in result.employees}
        self.assertEqual(result.cap_limit, 3)
        self.assertEqual([by_id[f"E{i}"].score for i in range(5)], [6, 6, 5, 5, 5])
        self.assertEqual(result.counts_before_cap[Grade.HIGH], 5)
        self.assertEqual(result.counts_after_cap[Grade.HIGH], 2)
        self.assertEqual({by_id[f"E{i}"].grade for i in (2, 3, 4)}, {Grade.MEDIUM})
        self.assertEqual({by_id[f"E{i}"].grade_before_cap for i in (2, 3, 4)}, {Grade.HIGH})

    def test_small_teams_merge_into_division_then_overall(self) -> None:
        layout = [("A", "A1", 6), ("A", "A2", 2), ("A", "A3", 3), ("B", "B1", 6), ("B", "B2", 2), ("C", "C1", 2)]
        employees = [
            Employee(f"{team}-{n}", division, team, date(2020, 1, 1))
            for division, team, size in layout
            for n in range(size)
        ]
        features = {e.employee_id: _features(e.employee_id, score=0) for e in employees}
        result = score_population(_dataset(employees), features)
        teams = {t.name: t for t in result.teams}
        self.assertEqual(set(teams), {"A1", "B1", f"A{SMALL_TEAMS_SUFFIX}", SMALL_TEAMS_ALL})
        self.assertEqual(teams[f"A{SMALL_TEAMS_SUFFIX}"].size, 5)
        self.assertEqual(teams[f"A{SMALL_TEAMS_SUFFIX}"].merged_from, ("A2", "A3"))
        self.assertEqual(teams[SMALL_TEAMS_ALL].size, 4)
        self.assertEqual(len(result.warnings), 1)


class BacktestTest(TempDirTest):
    def test_scores_identical_with_and_without_labels(self) -> None:
        build_workbook(self.workbook)
        self.analyze(out="labels", seed=3)
        no_labels = self.tmp / "no_labels.xlsx"
        build_workbook(no_labels, drop=("퇴사라벨",))
        self.analyze(no_labels, "nolabels", seed=3)
        with_labels, without = self.analysis("labels"), self.analysis("nolabels")
        for key in ("grades", "factors", "teams", "high_risk", "medium_risk_top", "feature_distribution"):
            self.assertEqual(with_labels[key], without[key], key)
        self.assertIsNone(without["backtest"])
        self.assertEqual(with_labels["backtest"]["evaluated"], 11)
        self.assertEqual(with_labels["backtest"]["leavers"], 3)


_PSEUDONYM = re.compile(r"\bP-\d+\b")


def _without_pseudonyms(value: object) -> object:
    """Replace every pseudonym with one placeholder, so two runs compare on content alone."""
    if isinstance(value, dict):
        return {key: _without_pseudonyms(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_without_pseudonyms(item) for item in value]
    if isinstance(value, str):
        return _PSEUDONYM.sub("P-*", value)
    return value


def _sheets(path: Path) -> dict[str, object]:
    return {name: [list(sheet.header), *map(list, sheet.rows)] for name, sheet in read_workbook(path).items()}


class TieOrderTest(TempDirTest):
    """D-29: people with the same score and grade are ordered by what the shared files already show."""

    def test_same_input_gives_same_content_apart_from_pseudonyms(self) -> None:
        build_workbook(self.workbook)
        for out, seed in (("a", 1), ("b", 2)):
            self.assertEqual(self.analyze(out=out, seed=seed)[0], ExitCode.OK)
        self.assertNotEqual(self.analysis("a")["high_risk"] + self.analysis("a")["medium_risk_top"], [])
        self.assertEqual(_without_pseudonyms(self.analysis("a")), _without_pseudonyms(self.analysis("b")))
        books = [_sheets(self.run_folder(out) / "result" / WORKBOOK) for out in ("a", "b")]
        self.assertEqual(_without_pseudonyms(books[0]), _without_pseudonyms(books[1]))

    def test_tie_keys_are_never_written(self) -> None:
        build_workbook(self.workbook)
        self.assertEqual(self.analyze()[0], ExitCode.OK)
        for path in (self.run_folder() / "result").iterdir():
            text = path.read_text(encoding="utf-8") if path.suffix == ".json" else json.dumps(_sheets(path))
            self.assertIsNone(re.search(r"[0-9a-f]{64}", text), path.name)

    def test_tie_key_ignores_the_employee_number(self) -> None:
        shown = {
            "unit": "알파팀", "division": "제품본부", "score": 3, "grade": Grade.MEDIUM,
            "grade_before_cap": Grade.MEDIUM, "fired": (Factor.EARLY_TENURE,), "not_evaluated": (),
            "reasons": ("근속 1년",),
        }  # fmt: skip
        people = [EmployeeResult(employee_id=e, **shown) for e in ("2101000", "2109999")]
        features = {p.employee_id: _features(p.employee_id, score=0) for p in people}
        keys = output.tie_keys(people, features, REFERENCE)
        self.assertEqual(keys["2101000"], keys["2109999"])
        self.assertNotEqual(keys["2101000"], output.tie_keys(people, features, date(2026, 5, 31))["2101000"])
        moved = [EmployeeResult(employee_id="2101000", **{**shown, "unit": "베타팀"})]
        self.assertNotEqual(keys["2101000"], output.tie_keys(moved, features, REFERENCE)["2101000"])


class OutputAndCheckTest(TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        build_workbook(self.workbook)
        code, out, _ = self.analyze()
        self.assertEqual(code, ExitCode.OK)
        self.assertIn("Run folder:", out)
        self.result = self.run_folder() / "result"

    def write_summary(self, extra: str = "", summary_lines: int = 3, result: Path | None = None, name: str = SUMMARY) -> None:
        analysis = self.analysis()
        count = analysis["population"]["employees"]
        numbered = "\n".join(f"{n}. 대상 {count}명 기준 요약입니다." for n in range(1, summary_lines + 1))
        sections = "\n\n".join(f"## {title}\n\n내용입니다." for title in check.SECTIONS[1:])
        text = (
            f"# 퇴직 위험 분석 보고 (기준일 2026-04-30)\n\n{check.DECISION_SUPPORT}\n\n"
            f"## 3줄 요약\n\n{numbered}\n\n{sections}\n{extra}\n"
        )
        (result or self.result).joinpath(name).write_text(text, encoding="utf-8")

    def check(self) -> tuple[int, str, str]:
        return run_cli("check", "--run", str(self.run_folder()), "--input", str(self.workbook))

    def test_result_files_hold_no_identifiers(self) -> None:
        texts = [(self.result / ANALYSIS).read_text(encoding="utf-8")]
        texts.extend(text for _, _, text in iter_cells(self.result / WORKBOOK))
        blob = "\n".join(texts)
        for index in range(12):
            self.assertNotIn(_employee_id(index), blob)
            self.assertNotIn(NAMES[index], blob)

    def test_id_map_is_private(self) -> None:
        id_map = self.run_folder() / "private" / "id_map.csv"
        self.assertEqual(stat.S_IMODE(id_map.stat().st_mode), 0o600)
        self.assertEqual(id_map.read_text(encoding="utf-8").splitlines()[0], "pseudonym,employee_id")

    def test_valid_summary_passes(self) -> None:
        self.write_summary()
        code, out, err = self.check()
        self.assertEqual(code, ExitCode.OK, err)
        self.assertIn("Check passed", out)

    def test_repeated_development_run_passes_check(self) -> None:
        for _ in range(2):
            code, _, err = run_cli(
                "analyze", "--input", str(self.workbook), "--reference-date", "2026-04-30", "--out", str(self.tmp / "dev"),
                version="0.3.5",
            )  # fmt: skip
            self.assertEqual(code, ExitCode.OK, err)
        run = self.tmp / "dev" / "2026-04-30_v0.3.5-r2"
        self.write_summary(result=run / "result", name="summary_2026-04-30_v0.3.5-r2.md")
        code, out, err = run_cli("check", "--run", str(run), "--input", str(self.workbook))
        self.assertEqual(code, ExitCode.OK, err)
        self.assertIn("Check passed", out)

    def test_missing_summary_exits_5(self) -> None:
        self.assertEqual(self.check()[0], ExitCode.SUMMARY_FAILED_CHECK)

    def test_name_in_summary_exits_5_without_printing_it(self) -> None:
        self.write_summary(extra=f"{NAMES[4]}님을 면담하세요.")
        code, out, err = self.check()
        self.assertEqual(code, ExitCode.SUMMARY_FAILED_CHECK)
        self.assertIn("(name)", err)
        self.assertNotIn(NAMES[4], out + err)

    def test_unknown_number_exits_5(self) -> None:
        self.write_summary(extra="퇴사 예상 인원은 987654.3명입니다.")
        code, _, err = self.check()
        self.assertEqual(code, ExitCode.SUMMARY_FAILED_CHECK)
        self.assertIn("number '987654.3' does not appear in the analysis file", err)

    def test_reason_copied_verbatim_passes(self) -> None:
        analysis = self.analysis()
        people = analysis["high_risk"] + analysis["medium_risk_top"]
        reasons = [r for person in people for r in person["reasons"] if any(c.isdigit() for c in r)]
        self.assertTrue(reasons, "the test workbook should give at least one reason with a number")
        self.write_summary(extra="\n".join(f"- {reason}" for reason in reasons))
        code, _, err = self.check()
        self.assertEqual(code, ExitCode.OK, err)

    def test_four_line_summary_exits_5(self) -> None:
        self.write_summary(summary_lines=4)
        code, _, err = self.check()
        self.assertEqual(code, ExitCode.SUMMARY_FAILED_CHECK)
        self.assertIn("has 4 numbered lines; it needs exactly 3", err)

    def test_identifier_in_analysis_json_exits_4(self) -> None:
        self.write_summary()
        path = self.result / ANALYSIS
        path.write_text(path.read_text(encoding="utf-8").replace("P-001", _employee_id(5), 1), encoding="utf-8")
        code, out, err = self.check()
        self.assertEqual(code, ExitCode.IDENTIFIER_IN_SCRIPT_OUTPUT)
        self.assertIn("(employee number)", err)
        self.assertNotIn(_employee_id(5), out + err)

    def test_identifier_in_workbook_exits_4_with_cell(self) -> None:
        self.write_summary()
        path = self.result / WORKBOOK
        sheets = read_workbook(path)
        rows = [(name, [list(s.header), *map(list, s.rows)]) for name, s in sheets.items()]
        rows[0][1][3][0] = NAMES[2]
        write_workbook(path, rows)
        code, _, err = self.check()
        self.assertEqual(code, ExitCode.IDENTIFIER_IN_SCRIPT_OUTPUT)
        self.assertIn("sheet '직원별 위험도', cell A4 (name)", err)


@unittest.skipUnless(FIXTURE.is_file(), "synthetic fixture not present")
class DashboardSheetsTest(TempDirTest):
    """Sheets make_dashboard reads: present, cut at the cutoff month, small cells hidden."""

    def setUp(self) -> None:
        super().setUp()
        build_workbook(self.workbook)
        code, _, _ = self.analyze()
        self.assertEqual(code, ExitCode.OK)
        self.sheets = read_workbook(self.run_folder() / "result" / WORKBOOK)

    def test_dashboard_sheets_present(self) -> None:
        for name in (output.INFO_SHEET, output.INDICATOR_SHEET, output.TEAM_METRIC_SHEET, output.TREND_SHEET):
            self.assertIn(name, self.sheets)
        info = dict(self.sheets[output.INFO_SHEET].rows)
        self.assertEqual(info["기준일"], "2026-04-30")
        self.assertEqual(len(self.sheets[output.INDICATOR_SHEET].rows), 12)
        self.assertEqual(self.sheets[output.TEAM_METRIC_SHEET].rows[0][0], rules.COMPANY_ROW)

    def test_trend_stops_at_cutoff_month(self) -> None:
        rows = self.sheets[output.TREND_SHEET].rows
        months = sorted({row[2] for row in rows})
        self.assertEqual(len(months), rules.TREND_MONTHS)
        self.assertEqual(months[-1], "2026-04")
        # The 200-hour May rows are traps after the reference date.
        self.assertTrue(all(float(row[4]) < 100 for row in rows if row[4] is not None))

    def test_small_team_month_mean_is_hidden(self) -> None:
        dataset, _ = load_dataset(self.workbook, REFERENCE)
        unit_of = {e.employee_id: ("작은팀", "제품본부") for e in dataset.employees[:2]}
        trend = monthly_overtime(dataset, unit_of)
        small = [row for row in trend if row.unit == "작은팀" and row.people]
        self.assertTrue(small)
        self.assertTrue(all(row.mean is None for row in small))


class FixtureTest(TempDirTest):
    """Rules v1 on the synthetic fixture. Figures were recorded when v1 was set."""

    def test_fixture_run(self) -> None:
        code, _, err = self.analyze(FIXTURE)
        self.assertEqual(code, ExitCode.OK, err)
        analysis = self.analysis()
        distribution = analysis["feature_distribution"]
        self.assertEqual((distribution["F-1"]["max"], distribution["F-3"]["max"], distribution["F-6"]["max"]), (17.23, 4.63, 40))
        counts = {f["id"]: f["count_all"] for f in analysis["factors"]}
        self.assertEqual(counts, {"H-1": 12, "H-2": 19, "H-3": 38, "H-4": 67, "H-5": 21, "H-6": 0})
        self.assertEqual(analysis["grades"]["after_cap"], {"상": 1, "중": 25, "하": 160})
        backtest = analysis["backtest"]
        self.assertEqual((backtest["evaluated"], backtest["leavers"], backtest["base_rate"]), (179, 22, 0.1229))
        self.assertTrue(backtest["indicative_only"])
        self.assertEqual(
            analysis["data_quality"]["rows_cut"]["v_attendance_monthly"], 532
        )
        self.assertEqual(analysis["data_quality"]["rows_cut"]["hr_performance_reviews"], 161)


class NoBytecodeTest(unittest.TestCase):
    """D-28: running the analysis script never writes __pycache__ beside it."""

    def test_running_the_script_writes_no_bytecode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            shutil.copytree(PLUGIN / "skills" / "analyze-hr-attrition-risk" / "scripts", scripts, ignore=shutil.ignore_patterns("__pycache__"))
            # Without the variables that would turn bytecode off (or move it) for the whole interpreter.
            env = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
            done = subprocess.run(
                [sys.executable, str(scripts / "hr_risk.py"), "--help"], capture_output=True, text=True, env=env, check=False,
            )  # fmt: skip
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse((scripts / "__pycache__").exists())


if __name__ == "__main__":
    unittest.main()
