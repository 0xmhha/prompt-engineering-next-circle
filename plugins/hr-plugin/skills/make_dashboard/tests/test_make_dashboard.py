"""Tests for make_dashboard. Run from the make_dashboard folder:

    python3 -B -m unittest discover -s tests

Workbooks are built in code with synthetic names. The filter test needs Node;
without it, that test is skipped and says so.
"""

import contextlib
import csv
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from collections.abc import Sequence
from typing import Final
from pathlib import Path
from xml.sax.saxutils import escape

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))

import make_dashboard  # noqa: E402
from errors import ExitCode  # noqa: E402
from share_check import scan_html  # noqa: E402
from sources import Identifiers, dates_in_name  # noqa: E402

NAMES = ("한가람", "두나래", "세봄이", "네모난", "오솔길", "육하원")
NUMBERS = tuple(f"{9300100 + i}" for i in range(len(NAMES)))
PSEUDONYMS = tuple(f"P-{i + 1:03d}" for i in range(len(NAMES)))
DATA_BLOCK = re.compile(r'<script id="dashboard-data" type="application/json">(.*?)</script>', re.S)
LOGIC_BLOCK = re.compile(r'<script id="dashboard-logic">(.*?)</script>', re.S)
FILTER_TEST = Path(__file__).resolve().parent / "filters_test.mjs"
# Tests run as a released plugin (no version in names) unless a test says otherwise.
RELEASED: Final = "1.0.0"
DASH = "dashboard_2026-04-30.html"
SHARE = "dashboard_share_2026-04-30.html"

Rows = Sequence[Sequence[object]]


def write_xlsx(path: Path, sheets: Sequence[tuple[str, Rows]]) -> None:
    """Write a minimal workbook with inline strings; enough for the reader under test."""
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def col(i: int) -> str:
        letters = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            letters = chr(65 + r) + letters
        return letters

    def sheet_xml(rows: Rows) -> str:
        out = []
        for r, row in enumerate(rows, start=1):
            cells = []
            for c, v in enumerate(row):
                if v is None:
                    continue
                ref = f"{col(c)}{r}"
                if isinstance(v, int | float):
                    cells.append(f'<c r="{ref}"><v>{v}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>')
            out.append(f'<row r="{r}">{"".join(cells)}</row>')
        return f'<?xml version="1.0"?><worksheet xmlns="{main}"><sheetData>{"".join(out)}</sheetData></worksheet>'

    with zipfile.ZipFile(path, "w") as z:
        names = "".join(
            f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, _) in enumerate(sheets, start=1)
        )
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>{names}</sheets></workbook>')
        rels = "".join(
            f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>',
        )
        for i, (_, rows) in enumerate(sheets, start=1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml(rows))


def result_sheets(*, drop: Sequence[str] = (), labels: bool = True, team: str = "알파팀") -> list[tuple[str, Rows]]:
    grades = ("상", "중", "하", "하", "하", "하")
    employees: list[list[object]] = [["가명ID", "조직", "본부", "점수", "등급", "상한 적용 전 등급", "요인", "판단 근거"]]
    indicators: list[list[object]] = [
        ["가명ID", "조직", "본부", "F-1 최근 3개월 월평균 초과근무(시간)", "F-4 평가 등급 변화(단계)", "판정 못 한 지표"]
    ]
    for i, pid in enumerate(PSEUDONYMS):
        employees.append([pid, team, "제품본부", 5 - i, grades[i], grades[i], "평가 하락", "최근 확정 평가가 직전보다 1단계 낮아짐"])
        indicators.append([pid, team, "제품본부", 10 + i, None if i == 5 else -1, "F-4: 확정 평가가 2회 미만" if i == 5 else ""])
    backtest: Rows = (
        [["항목", "값"], ["평가 대상", 6], ["lift", 3.0], ["참고용(퇴사자 부족)", "예"], [],
         ["등급", "인원", "퇴사자", "퇴사율"], ["상", 1, 1, 1], [], ["반례", "가명ID"], ["하 등급 퇴사자", "P-004"]]
        if labels else [["항목", "값"], ["백테스트", "퇴사 기록 없음: 점수를 실제 퇴사와 비교하지 않았습니다."]]
    )  # fmt: skip
    sheets: list[tuple[str, Rows]] = [
        ("직원별 위험도", employees),
        ("조직별 위험도", [["조직", "본부", "인원", "상", "중", "하", "등급", "주요 요인", "합산된 팀"],
                     [team, "제품본부", 6, 1, 1, 4, "중", "평가 하락", ""]]),
        ("백테스트", backtest),
        ("데이터 품질", [["항목", "값"], ["꺼진 요인: H-6 관리자 변경", "관리자 이력 데이터가 입력에 없음"]]),
        ("점수 규칙", [["항목", "값"], ["규칙 버전", "v1"], ["H-3 평가 하락", "+2점: 최근 확정 평가가 직전보다 낮음"]]),
        ("분석 정보", [["항목", "값"], ["기준일", "2026-04-30"], ["재직자", 6], ["전사 평균 F-1 최근 3개월 월평균 초과근무(시간)", 12.5],
                   ["한계", "요인은 퇴사의 원인이 아닙니다."]]),
        ("직원별 지표", indicators),
        ("조직 지표", [["조직", "본부", "인원", "평균 최근 3개월 월평균 초과근무(시간)", "평가 하락 비율"],
                   ["전사", "", 6, 12.5, 0.8], [team, "제품본부", 6, 12.5, 0.8]]),
        ("월별 초과근무", [["조직", "본부", "월", "인원", "월평균 초과근무(시간)"], ["전사", "", "2026-03", 6, 12.0],
                     ["전사", "", "2026-04", 6, 13.0], [team, "제품본부", "2026-03", 6, 12.0], [team, "제품본부", "2026-04", 2, None]]),
    ]  # fmt: skip
    return [(n, rows) for n, rows in sheets if n not in drop]


class BuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.run = self.tmp / "2026-04-30"
        (self.run / "result").mkdir(parents=True)
        (self.run / "private").mkdir(mode=0o700)
        self.result = self.run / "result" / "hr_attrition_risk_2026-04-30.xlsx"
        self.hr = self.tmp / "hr.xlsx"
        write_xlsx(self.result, result_sheets())
        self.write_hr("2026-04-30")
        with (self.run / "private" / "id_map.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["pseudonym", "employee_id"])
            writer.writerows(zip(PSEUDONYMS, NUMBERS, strict=True))

    def write_hr(self, as_of: str | int | None) -> None:
        header = ["employee_id", "name", "age"] + (["as_of"] if as_of is not None else [])
        rows = [[n, m, 30] + ([as_of] if as_of is not None else []) for n, m in zip(NUMBERS, NAMES, strict=True)]
        write_xlsx(self.hr, [("v_employees_current", [header, *rows])])

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def build(self, *extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = make_dashboard.main(["build", "--result", str(self.result), *extra], version=lambda: RELEASED)
        return code, out.getvalue(), err.getvalue()

    def data(self, path: Path) -> dict[str, object]:
        match = DATA_BLOCK.search(path.read_text(encoding="utf-8"))
        assert match is not None
        return json.loads(match.group(1))

    def test_result_only_builds_pseudonymous_and_share(self) -> None:
        code, out, _ = self.build()
        self.assertEqual(code, ExitCode.OK)
        dashboard, share = self.run / "result" / DASH, self.run / "result" / SHARE
        self.assertEqual(self.data(dashboard)["variant"], "pseudonymous")
        self.assertEqual(len(self.data(dashboard)["employees"]), 6)  # type: ignore[arg-type]
        self.assertIn("가명ID로만 표시", out)
        self.assertFalse((self.run / "private" / DASH).exists())
        share_text = share.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"P-\d{3}", share_text))
        self.assertEqual(self.data(share)["employees"], [])

    def test_named_version_goes_to_private_and_share_has_no_identifiers(self) -> None:
        code, _, _ = self.build("--input", str(self.hr))
        self.assertEqual(code, ExitCode.OK)
        named = self.run / "private" / DASH
        self.assertEqual(stat.S_IMODE(named.stat().st_mode), 0o600)
        payload = self.data(named)
        self.assertEqual(payload["variant"], "named")
        people = {(e["emp"], e["name"]) for e in payload["employees"]}  # type: ignore[union-attr]
        self.assertEqual(people, set(zip(NUMBERS, NAMES, strict=True)))
        share = (self.run / "result" / SHARE).read_text(encoding="utf-8")
        for number, name in zip(NUMBERS, NAMES, strict=True):
            self.assertNotIn(number, share)
            self.assertNotIn(name, share)

    def test_mismatched_id_map_is_rejected_and_nothing_written(self) -> None:
        other = self.tmp / "other_map.csv"
        other.write_text("pseudonym,employee_id\nP-099,9999999\n", encoding="utf-8")
        code, _, err = self.build("--input", str(self.hr), "--id-map", str(other))
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("does not match", err)
        self.assertFalse((self.run / "result" / SHARE).exists())

    def test_missing_id_map_falls_back_to_pseudonyms_with_reason(self) -> None:
        (self.run / "private" / "id_map.csv").unlink()
        code, out, _ = self.build("--input", str(self.hr))
        self.assertEqual(code, ExitCode.OK)
        self.assertIn("id_map.csv", out)
        self.assertEqual(self.data(self.run / "result" / DASH)["variant"], "pseudonymous")

    def test_reference_date_mismatch_stops_before_writing(self) -> None:
        for as_of in ("2026-03-31", 46112):  # ISO text and an Excel date serial (2026-03-31)
            with self.subTest(as_of=as_of):
                self.write_hr(as_of)
                code, out, err = self.build("--input", str(self.hr))
                self.assertEqual(code, ExitCode.INPUT_REJECTED)
                self.assertIn("기준일 불일치", err)
                self.assertIn("2026-03-31", err)
                self.assertEqual(out, "")
                self.assertFalse((self.run / "result" / SHARE).exists())
                self.assertFalse((self.run / "private" / DASH).exists())

    def test_reference_date_as_excel_serial_matches(self) -> None:
        self.write_hr(46142)  # 2026-04-30
        self.assertEqual(self.build("--input", str(self.hr))[0], ExitCode.OK)

    def test_unknown_hr_reference_date_stops(self) -> None:
        self.write_hr(None)
        code, _, err = self.build("--input", str(self.hr))
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("확인할 수 없어", err)

    def test_month_only_result_compares_months(self) -> None:
        renamed = self.tmp / "퇴직위험_결과_202604.xlsx"
        shutil.copy(self.result, renamed)
        self.result = renamed
        self.assertEqual(self.build("--input", str(self.hr), "--id-map", str(self.run / "private" / "id_map.csv"))[0], ExitCode.OK)
        self.write_hr("2026-05-31")
        code, _, err = self.build("--input", str(self.hr), "--overwrite")
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("기준일 불일치", err)

    def test_dates_in_name_match_the_analysis_skill(self) -> None:
        cases = {
            "hr_fixture_2026-04-30": {"2026-04-30"},
            "인사데이터_20260430": {"2026-04-30"},
            "퇴직위험_결과_202604": {"2026-04"},
            "hr_2026-04": {"2026-04"},
            "hr_attrition_risk_2026-04-30_v0.3.6": {"2026-04-30"},
            "hr_attrition_risk_2026-04-30_v0.3.6-r2": {"2026-04-30"},
            "hr_202604_2026-05-31": {"2026-04", "2026-05-31"},
            "hr_v2_final": set(),
            "hr_2026-13-01": set(),
        }
        for stem, expected in cases.items():
            with self.subTest(stem=stem):
                self.assertEqual(dates_in_name(stem), expected)

    def test_hr_workbook_date_from_compact_file_name(self) -> None:
        compact = self.tmp / "인사데이터_20260430.xlsx"
        self.hr.rename(compact)
        self.hr = compact
        self.write_hr(None)
        self.assertEqual(self.build("--input", str(self.hr))[0], ExitCode.OK)

    def test_versioned_run_folder_gives_the_date_without_info_sheet(self) -> None:
        versioned = self.tmp / "2026-04-30_v0.3.6"
        self.run.rename(versioned)
        self.run = versioned
        self.result = versioned / "result" / "결과.xlsx"
        write_xlsx(self.result, result_sheets(drop=("분석 정보",)))
        self.assertEqual(self.build()[0], ExitCode.OK)
        share = versioned / "result" / "dashboard_share_2026-04-30.html"
        self.assertEqual(self.data(share)["reference_date"], "2026-04-30")

    def test_missing_optional_sheets_show_reasons(self) -> None:
        write_xlsx(self.result, result_sheets(drop=("월별 초과근무", "조직 지표", "분석 정보", "직원별 지표")))
        code, out, _ = self.build()
        self.assertEqual(code, ExitCode.OK)
        payload = self.data(self.run / "result" / SHARE)
        unavailable = payload["unavailable"]
        assert isinstance(unavailable, dict)
        for section in ("trend", "heatmap", "limits", "indicators"):
            self.assertIn(section, unavailable)
        self.assertIn("Not shown", out)
        # The run folder name still gives the reference date.
        self.assertEqual(payload["reference_date"], "2026-04-30")

    def test_no_labels_gives_backtest_reason(self) -> None:
        write_xlsx(self.result, result_sheets(labels=False))
        self.assertEqual(self.build()[0], ExitCode.OK)
        payload = self.data(self.run / "result" / SHARE)
        self.assertIsNone(payload["backtest"])
        self.assertIn("퇴사 기록이 없어", str(payload["unavailable"]))

    def test_missing_required_sheet_exits_2(self) -> None:
        write_xlsx(self.result, result_sheets(drop=("조직별 위험도",)))
        code, _, err = self.build()
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("조직별 위험도", err)

    def test_existing_files_need_overwrite(self) -> None:
        self.assertEqual(self.build()[0], ExitCode.OK)
        self.assertEqual(self.build()[0], ExitCode.INPUT_REJECTED)
        self.assertEqual(self.build("--overwrite")[0], ExitCode.OK)

    def test_development_version_is_in_file_names_and_released_is_not(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = make_dashboard.main(["build", "--result", str(self.result)], version=lambda: "0.3.5")
        self.assertEqual(code, ExitCode.OK)
        self.assertTrue((self.run / "result" / "dashboard_2026-04-30_v0.3.5.html").is_file())
        self.assertTrue((self.run / "result" / "dashboard_share_2026-04-30_v0.3.5.html").is_file())
        self.assertEqual(self.build()[0], ExitCode.OK)
        self.assertTrue((self.run / "result" / SHARE).is_file())

    def test_repeated_run_folder_suffix_is_in_file_names(self) -> None:
        repeated = self.tmp / "2026-04-30_v0.3.5-r2"
        self.run.rename(repeated)
        self.run = repeated
        self.result = repeated / "result" / "hr_attrition_risk_2026-04-30_v0.3.5-r2.xlsx"
        (repeated / "result" / "hr_attrition_risk_2026-04-30.xlsx").rename(self.result)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = make_dashboard.main(["build", "--result", str(self.result), "--input", str(self.hr)], version=lambda: "0.3.5")
        self.assertEqual(code, ExitCode.OK, err.getvalue())
        self.assertTrue((repeated / "private" / "dashboard_2026-04-30_v0.3.5-r2.html").is_file())
        share = repeated / "result" / "dashboard_share_2026-04-30_v0.3.5-r2.html"
        self.assertEqual(self.data(share)["reference_date"], "2026-04-30")

    def test_output_inside_a_plugin_is_rejected(self) -> None:
        (self.tmp / ".claude-plugin").mkdir()
        (self.tmp / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
        code, _, err = self.build("--input", str(self.hr))
        self.assertEqual(code, ExitCode.INPUT_REJECTED)
        self.assertIn("inside the plugin folder", err)
        self.assertFalse((self.run / "result" / SHARE).exists())
        self.assertFalse((self.run / "private" / DASH).exists())

    def test_identifier_leaking_into_share_exits_4_without_printing_it(self) -> None:
        write_xlsx(self.result, result_sheets(team=f"{NAMES[0]}팀"))
        code, out, err = self.build("--input", str(self.hr))
        self.assertEqual(code, ExitCode.PRIVACY_CHECK_FAILED)
        self.assertNotIn(NAMES[0], out + err)
        self.assertFalse((self.run / "result" / SHARE).exists())

    def test_share_check_finds_external_url_and_pseudonym(self) -> None:
        html = '<script src="https://cdn.example/x.js"></script><p>P-001</p><svg xmlns="http://www.w3.org/2000/svg"></svg>'
        kinds = {p.kind for p in scan_html("x", html, None, allow_identifiers=False, allow_pseudonyms=False)}
        self.assertEqual(kinds, {"external URL", "per-person pseudonym"})
        clean = '<svg xmlns="http://www.w3.org/2000/svg"></svg>'
        self.assertEqual(scan_html("x", clean, Identifiers(frozenset(), frozenset()), allow_identifiers=False, allow_pseudonyms=False), [])

    def test_generated_files_have_no_external_url(self) -> None:
        self.assertEqual(self.build("--input", str(self.hr))[0], ExitCode.OK)
        for path in (self.run / "private" / DASH, self.run / "result" / SHARE):
            urls = set(re.findall(r"https?://[^\s\"'<>)]+", path.read_text(encoding="utf-8")))
            self.assertLessEqual(urls, {"http://www.w3.org/2000/svg"})

    @unittest.skipIf(shutil.which("node") is None, "Node is not installed: filter behaviour not tested")
    def write_blank_grades(self, rows: Sequence[int]) -> None:
        sheets = result_sheets()
        employees = [list(r) for r in sheets[0][1]]
        for i in rows:
            employees[i + 1][3:6] = [None, "", ""]
        sheets[0] = (sheets[0][0], employees)
        # Keep the team sheet consistent: it counts graded people only.
        graded = [r[4] for r in employees[1:] if r[4]]
        teams = [list(r) for r in sheets[1][1]]
        teams[1][3:6] = [graded.count(g) for g in ("상", "중", "하")]
        sheets[1] = (sheets[1][0], teams)
        write_xlsx(self.result, sheets)

    def test_totals_give_unclassified_and_high_ratio(self) -> None:
        cases = {
            "no blank": ((), 6, 0, 16.7, 0),
            "two blank": ((4, 5), 6, 2, 16.7, 2),
            "all blank": (tuple(range(len(PSEUDONYMS))), 6, 6, 0.0, 6),
        }
        for name, (blank, people, unclassified, ratio, team_unclassified) in cases.items():
            with self.subTest(name):
                self.write_blank_grades(blank)
                self.assertEqual(self.build("--overwrite")[0], ExitCode.OK)
                for file in (DASH, SHARE):
                    payload = self.data(self.run / "result" / file)
                    totals = payload["totals"]
                    assert isinstance(totals, dict)
                    self.assertEqual(totals["people"], people)
                    self.assertEqual(totals["counts"]["미분류"], unclassified)
                    self.assertEqual(totals["high_ratio"], ratio)
                    self.assertEqual(payload["teams"][0]["unclassified"], team_unclassified)

    def test_unknown_grade_or_missing_score_is_still_rejected(self) -> None:
        for name, cells in {"unknown grade": [3, "최상", "최상"], "graded without score": [None, "상", "상"]}.items():
            with self.subTest(name):
                sheets = result_sheets()
                employees = [list(r) for r in sheets[0][1]]
                employees[1][3:6] = cells
                sheets[0] = (sheets[0][0], employees)
                write_xlsx(self.result, sheets)
                code, _, err = self.build()
                self.assertEqual(code, ExitCode.INPUT_REJECTED)
                self.assertIn("valid score or grade", err)

    def test_filters_with_unclassified_rows(self) -> None:
        self.write_blank_grades((4, 5))
        self.test_filters_never_change_scores()

    def test_filters_never_change_scores(self) -> None:
        self.assertEqual(self.build()[0], ExitCode.OK)
        for name in (DASH, SHARE):
            text = (self.run / "result" / name).read_text(encoding="utf-8")
            logic, data = LOGIC_BLOCK.search(text), DATA_BLOCK.search(text)
            assert logic is not None and data is not None
            env = {**os.environ, "HRD_LOGIC": logic.group(1), "HRD_DATA": data.group(1)}
            done = subprocess.run(
                ["node", str(FILTER_TEST)], env=env, capture_output=True, text=True, timeout=60, check=False
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class NoBytecodeTest(unittest.TestCase):
    """D-28: running the dashboard script never writes __pycache__ beside it."""

    def test_running_the_script_writes_no_bytecode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            shutil.copytree(SKILL / "scripts", scripts, ignore=shutil.ignore_patterns("__pycache__"))
            # Without the variables that would turn bytecode off (or move it) for the whole interpreter.
            env = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
            done = subprocess.run(
                [sys.executable, str(scripts / "make_dashboard.py"), "--help"], capture_output=True, text=True, env=env, check=False,
            )  # fmt: skip
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse((scripts / "__pycache__").exists())


if __name__ == "__main__":
    unittest.main()
