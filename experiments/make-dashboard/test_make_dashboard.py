"""Tests for the make_dashboard skill on invented result workbooks.

Run: python3 -m unittest test_make_dashboard
Every person and organization here is made up.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True  # leave no __pycache__ in the plugin folder
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins/hr-plugin-pure/make_dashboard/scripts"))
import make_dashboard as md  # noqa: E402

Sheets = dict[str, list[list[str]]]


def write_xlsx(path: Path, sheets: Sheets) -> None:
    """Write the sheets as inline strings; the first row of each is the header."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    names, rels = "", ""
    with zipfile.ZipFile(path, "w") as archive:
        for i, (name, rows) in enumerate(sheets.items(), 1):
            body = "".join(
                f'<row r="{r}">' + "".join(f'<c r="{chr(65 + c)}{r}" t="inlineStr"><is><t>{escape(v)}</t></is></c>' for c, v in enumerate(row)) + "</row>"
                for r, row in enumerate(rows, 1)
            )
            archive.writestr(f"xl/worksheets/sheet{i}.xml", f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>')
            names += f'<sheet name="{name}" sheetId="{i}" r:id="r{i}"/>'
            rels += f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml"/>'
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>{names}</sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", f"<Relationships>{rels}</Relationships>")


def average(cells: list[str]) -> str:
    numbers = [float(c) for c in cells if c != md.UNJUDGED]
    return f"{sum(numbers) / len(numbers):.1f}" if numbers else md.UNJUDGED


def recount(sheets: Sheets) -> Sheets:
    """Rebuild the organization and definition sheets from the employee rows, as hr-risk does."""
    header, *rows = sheets[md.SHEET_EMPLOYEES]
    people = [dict(zip(header, row)) for row in rows]
    company = {a: average([p[a] for p in people]) for a in md.AXES}
    orgs, org_axes = [[*md.REQUIRED[md.SHEET_ORGS]]], [["조직", *md.AXES, "설문", "응답자 수", "응답률", "설문 관리자", "설문 성장"]]
    for org in dict.fromkeys(p["조직"] for p in people):
        own = [p for p in people if p["조직"] == org]
        tiers = [p["등급"] for p in own]
        judged = len(own) - tiers.count(md.UNJUDGED)
        means = {a: average([p[a] for p in own]) for a in md.AXES}
        above = [a for a in md.AXES if md.UNJUDGED not in (means[a], company[a]) and float(means[a]) > float(company[a])][:2]
        ratio = f"{100 * tiers.count('상') / judged:.1f}" if judged else md.UNJUDGED
        orgs.append([org, str(len(own)), str(judged), average([p["종합 점수"] for p in own]), *(str(tiers.count(t)) for t in md.TIERS), ratio, "소규모, 해석 주의" if len(own) < 10 else "해당 없음", ", ".join(above) or "해당 없음"])
        org_axes.append([org, *means.values(), "S-1", "4", "40.0", "표시 안 함", "62.5"])
    definitions = [[*md.REQUIRED[md.SHEET_DEFINITIONS]]]
    for a, unit, base in zip(md.AXES, ["단계", "점", "시간", "년", "일"], ["해당 없음", "해당 없음", "10.0", "1.2", "해당 없음"]):
        cells = [p[a] for p in people]
        definitions.append([a, unit, "2.0", base, company[a], str(cells.count("0.0")), str(cells.count("100.0")), str(cells.count(md.UNJUDGED))])
    return {**sheets, md.SHEET_ORGS: orgs, md.SHEET_ORG_AXES: org_axes, md.SHEET_DEFINITIONS: definitions}


def result_sheets(sizes: dict[str, int]) -> Sheets:
    """Build a result workbook with the given organization sizes. The last person is 판단 불가."""
    employees = [[*md.REQUIRED[md.SHEET_EMPLOYEES]]]
    raw = [[*md.REQUIRED[md.SHEET_RAW]]]
    members = [org for org, n in sizes.items() for _ in range(n)]
    tiers = [t for t, n in zip(md.TIERS, md.expected_tiers(len(members) - 1)) for _ in range(n)] + [md.UNJUDGED]
    for i, (org, tier) in enumerate(zip(members, tiers), 1):
        person, unjudged = f"E{i:03d}", tier == md.UNJUDGED
        scores = [md.UNJUDGED] * 3 + ["0.0", "0.0"] if unjudged else ["50.0", "0.0", "100.0", "0.0", "33.3"]
        reason = "해당 신호 없음" if unjudged else "교육 부족 10.0시간(100.0), 평가 하락 1.0단계(50.0)"
        employees.append([person, "본부", org, "L3", md.UNJUDGED if unjudged else "36.7", tier, *scores, "고", "Q1", reason])
        raw.append([person, *([md.UNJUDGED] * 3 + ["0.0", "0.0"] if unjudged else ["1.0", "0.0", "10.0", "0.0", "1.0"]), "예" if i == 1 else "아니오", "7" if i == 2 else "12"])
    return recount({
        md.SHEET_EMPLOYEES: employees,
        md.SHEET_RAW: raw,
        md.SHEET_ORGS: [],
        md.SHEET_ORG_AXES: [],
        md.SHEET_DEFINITIONS: [],
        md.SHEET_MEMO: [["단계", "내용"], ["재사용", "기준일 2026-03-31. 원본 sample.xlsx"]],
    })


def embedded(html: str) -> dict:
    """Return the data object written into a page."""
    match = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)
    assert match is not None
    return json.loads(match.group(1))


class DashboardTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.result = self.dir / "퇴직위험_결과_209901.xlsx"  # the date in the name is wrong on purpose

    def run_main(self, sheets: Sheets | None = None) -> tuple[int, str]:
        if sheets is not None:
            write_xlsx(self.result, sheets)
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["make_dashboard.py", "--result", str(self.result)]), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return md.main(), err.getvalue()

    def pages(self, sizes: dict[str, int]) -> tuple[dict, str]:
        self.assertEqual(self.run_main(result_sheets(sizes)), (0, ""))
        share = (self.dir / "dashboard_share.html").read_text("utf-8")
        return embedded((self.dir / "dashboard.html").read_text("utf-8")), re.sub(r"base64,[^)]+", "", share)  # fonts are not text

    def assert_stops(self, sheets: Sheets | None, *words: str) -> None:
        code, err = self.run_main(sheets)
        self.assertEqual(code, md.EXIT_BAD_INPUT)
        for word in ("[중단]", *words):
            self.assertIn(word, err)
        self.assertEqual(list(self.dir.glob("*.html")), [])

    def test_values_equal_the_workbook(self) -> None:
        sheets = result_sheets({"가팀": 12, "나팀": 11})
        data, _ = self.pages({"가팀": 12, "나팀": 11})
        header, *rows = sheets[md.SHEET_EMPLOYEES]
        for row, shown in zip(rows, data["employees"], strict=True):
            source = dict(zip(header, row))
            self.assertEqual((shown["id"], shown["org"], shown["tier"]), (source["순번ID"], source["조직"], source["등급"]))
            for column, value in [("종합 점수", shown["score"]), *shown["axes"].items()]:
                self.assertEqual(str(value), source[column])
        self.assertEqual(data["employees"][0]["raw"]["교육 부족"], 10.0)
        self.assertEqual(data["units"]["교육 부족"], "시간")

    def test_base_date_comes_from_the_memo_not_the_file_name(self) -> None:
        self.assertEqual(self.pages({"가팀": 12})[0]["ref_date"], "2026-03-31")

    def test_unjudged_stays_a_label_and_is_counted(self) -> None:
        data, _ = self.pages({"가팀": 12})
        self.assertEqual(data["employees"][-1]["score"], md.UNJUDGED)
        self.assertEqual(data["tier_counts"], {"상": 1, "중": 3, "하": 7, md.UNJUDGED: 1})

    def test_every_missing_column_and_sheet_stops_with_its_name(self) -> None:
        good = result_sheets({"가팀": 12})
        for sheet, columns in md.REQUIRED.items():
            with self.subTest(sheet=sheet):
                self.assert_stops({k: v for k, v in good.items() if k != sheet}, sheet)
            for column in columns:
                with self.subTest(sheet=sheet, column=column):
                    broken = copy.deepcopy(good)
                    broken[sheet][0][broken[sheet][0].index(column)] = "다른 이름"
                    self.assert_stops(broken, sheet, column)

    def test_bad_values_stop(self) -> None:
        for sheet, row, column, value in [
            (md.SHEET_EMPLOYEES, 1, 4, ""),
            (md.SHEET_EMPLOYEES, 1, 5, "최상"),
            (md.SHEET_RAW, 1, 0, "E999"),
            (md.SHEET_MEMO, 1, 1, "기준일 미정"),
        ]:
            with self.subTest(sheet=sheet, column=column):
                sheets = result_sheets({"가팀": 12})
                sheets[sheet][row][column] = value
                self.assert_stops(sheets)

    def test_main_signals_are_the_workbook_answer(self) -> None:
        """The rounded scores say 평가 하락 comes first, but hr-risk ranked the unrounded ones."""
        sheets = result_sheets({"가팀": 12, "나팀": 11})
        sheets[md.SHEET_EMPLOYEES][1][-1] = "결근 1.0일(33.3), 교육 부족 10.0시간(100.0)"
        sheets[md.SHEET_ORGS][1][-1] = "승진 정체, 결근"
        self.assertEqual(self.run_main(sheets), (0, ""))
        data = embedded((self.dir / "dashboard.html").read_text("utf-8"))
        self.assertEqual(data["employees"][0]["main"], ["결근", "교육 부족"])
        self.assertEqual(data["orgs"][0]["main"], ["승진 정체", "결근"])
        self.assertEqual(data["employees"][-1]["main"], [])

    def test_leave_and_attendance_months_reach_only_the_hr_page(self) -> None:
        data, share = self.pages({"가팀": 12})
        self.assertEqual([e["on_leave"] for e in data["employees"][:2]], [True, False])
        self.assertEqual([e["months"] for e in data["employees"][:3]], [12.0, 7.0, 12.0])
        for word in ("on_leave", "휴직", "months"):
            self.assertNotIn(word, share)

    def test_scoring_rules_are_read(self) -> None:
        rules = self.pages({"가팀": 12})[0]["rules"]
        self.assertEqual(rules["교육 부족"], {"cap": 2.0, "base": 10.0, "zero": 0.0, "full": 11.0, "unknown": 1.0})
        self.assertIsNone(rules["결근"]["base"])

    def test_sheets_that_contradict_each_other_stop(self) -> None:
        for label, sheet, row, column, value, word in [
            ("score above 100", md.SHEET_EMPLOYEES, 1, 4, "136.7", "0~100"),
            ("infinite score", md.SHEET_EMPLOYEES, 1, 4, "inf", "숫자도"),
            ("tier without score", md.SHEET_EMPLOYEES, 1, 4, md.UNJUDGED, "판단 불가"),
            ("higher tier with lower score", md.SHEET_EMPLOYEES, 1, 4, "1.0", "등급 순서"),
            ("unknown performance", md.SHEET_EMPLOYEES, 1, 11, "최고", "성과 3구간"),
            ("unreadable reason", md.SHEET_EMPLOYEES, 1, 13, "연봉 1.0(10.0)", "판단 근거"),
            ("reason with a zero axis", md.SHEET_EMPLOYEES, 1, 13, "승진 정체 0.0년(0.0)", "판단 근거"),
            ("blank organization", md.SHEET_EMPLOYEES, 1, 2, "", "빈칸"),
            ("raw value missing", md.SHEET_RAW, 1, 1, md.UNJUDGED, "원값"),
            ("leave is not yes or no", md.SHEET_RAW, 1, 6, "휴직", "휴직 여부"),
            ("more than twelve months", md.SHEET_RAW, 1, 7, "13", "근태 개월 수"),
            ("absence score without attendance", md.SHEET_RAW, 1, 7, "0", "결근 점수"),
            ("wrong organization size", md.SHEET_ORGS, 1, 1, "13", "가팀"),
            ("wrong organization tier count", md.SHEET_ORGS, 1, 4, "2", "가팀"),
            ("wrong organization score", md.SHEET_ORGS, 1, 3, "40.0", "가팀"),
            ("wrong company average", md.SHEET_DEFINITIONS, 1, 4, "12.0", "평가 하락"),
            ("wrong unjudged count", md.SHEET_DEFINITIONS, 1, 7, "0", "평가 하락"),
        ]:
            with self.subTest(label):
                sheets = result_sheets({"가팀": 12})
                sheets[sheet][row][column] = value
                self.assert_stops(sheets, word)

    def test_tier_sizes_follow_the_hr_risk_rule(self) -> None:
        for judged, expected in [(186, (19, 55, 112)), (5, (1, 1, 3)), (4, (0, 2, 2)), (0, (0, 0, 0))]:
            with self.subTest(judged=judged):
                self.assertEqual(md.expected_tiers(judged), expected)

    def test_forty_percent_read_as_the_size_of_the_middle_tier_stops(self) -> None:
        """One real hr-risk run gave 중 40% of the people instead of ending it at 40%."""
        sheets = result_sheets({"가팀": 21})
        for row in sheets[md.SHEET_EMPLOYEES][3:11]:
            row[5] = "중"
        self.assert_stops(recount(sheets), "2/8/10명", "2/6/12명")

    def test_roster_changes_only_when_the_ids_could_mean_other_people(self) -> None:
        first = self.pages({"가팀": 12, "나팀": 11})[0]["roster"]
        rescored = result_sheets({"가팀": 12, "나팀": 11})
        rescored[md.SHEET_EMPLOYEES][1][4] = "50.0"
        self.assertEqual(self.run_main(recount(rescored)), (0, ""))
        self.assertEqual(embedded((self.dir / "dashboard.html").read_text("utf-8"))["roster"], first)
        self.assertNotEqual(self.pages({"가팀": 11, "나팀": 12})[0]["roster"], first)

    def test_missing_or_broken_file_stops(self) -> None:
        self.assert_stops(None, "찾을 수 없습니다")
        self.result.write_text("not a workbook", "utf-8")
        self.assert_stops(None, ".xlsx")

    def test_share_page_has_no_person_and_no_memo(self) -> None:
        _, share = self.pages({"가팀": 12, "나팀": 4, "다팀": 8})
        self.assertNotRegex(share, r"E\d{3,}")
        self.assertNotIn("employees", embedded(share))
        self.assertNotIn("memo", embedded(share))
        self.assertNotIn("roster", embedded(share))

    def test_share_page_holds_only_the_agreed_values(self) -> None:
        data, share = self.pages({"가팀": 12, "나팀": 4, "다팀": 8})
        shared = embedded(share)
        self.assertEqual(set(shared), {"ref_date", "total", "tier_counts", "axes", "company", "orgs", "merged"})
        self.assertEqual(set(shared["orgs"][0]), {"org", "n", "judged", "score", "counts", "high_ratio", "small", "axes"})
        self.assertEqual(set(shared["merged"]), {"names", "n", "counts"})
        self.assertEqual([o["org"] for o in shared["orgs"]], [o["org"] for o in data["orgs"] if not o["small"]])  # workbook order, not by score

    def test_both_pages_use_the_same_style_values_and_actions(self) -> None:
        hr, share = (path.read_text("utf-8") for path in (md.TEMPLATE, md.SHARE_TEMPLATE))
        for pattern in (r":root\{\n.*?\}", r"const ACTION = (\[.*?\]);"):
            self.assertEqual(re.search(pattern, hr, re.S).group(0), re.search(pattern, share, re.S).group(0))

    def test_id_list_folder_is_the_one_hr_risk_writes_to(self) -> None:
        folder = "out/hr-plugin/hr-risk-private"
        skill = Path(md.__file__).resolve().parents[2] / "hr-risk" / "SKILL.md"
        self.assertIn(f"`{folder}/`에 저장한다", skill.read_text("utf-8"))
        _, share = self.pages({"가팀": 12})
        self.assertIn(folder, (self.dir / "dashboard.html").read_text("utf-8"))
        self.assertNotIn(folder, share)

    def test_survey_is_shown_as_written_and_kept_out_of_the_share_page(self) -> None:
        data, share = self.pages({"가팀": 12, "나팀": 11})
        self.assertEqual(data["orgs"][0]["survey"], {"id": "S-1", "n": "4", "rate": "40.0", "dims": {"관리자": "표시 안 함", "성장": 62.5}})
        self.assertNotIn("survey", share)
        self.assertNotIn("62.5", share)

    def test_workbook_without_a_survey_still_works(self) -> None:
        sheets = result_sheets({"가팀": 12})
        sheets[md.SHEET_ORG_AXES] = [row[:6] for row in sheets[md.SHEET_ORG_AXES]]
        self.assertEqual(self.run_main(sheets), (0, ""))
        self.assertIsNone(embedded((self.dir / "dashboard.html").read_text("utf-8"))["orgs"][0]["survey"])

    def test_running_the_script_leaves_nothing_in_the_plugin(self) -> None:
        scripts = self.dir / "scripts"
        shutil.copytree(Path(md.__file__).parent, scripts, ignore=shutil.ignore_patterns("__pycache__"))
        write_xlsx(self.dir / "result.xlsx", result_sheets({"가팀": 12}))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        command = [sys.executable, str(scripts / "make_dashboard.py"), "--result", str(self.dir / "result.xlsx")]
        done = subprocess.run(command, env=env, check=True, capture_output=True, text=True)
        self.assertIn("기준일: 2026-03-31\n대상: 12명 (상 1명, 중 3명, 하 7명, 판단 불가 1명)", done.stdout)
        self.assertFalse((scripts / "__pycache__").exists())

    def test_page_is_one_file_that_needs_no_network(self) -> None:
        self.pages({"가팀": 12})
        for name in ("dashboard.html", "dashboard_share.html"):
            html = (self.dir / name).read_text("utf-8")
            self.assertNotRegex(html, r"__[A-Z]+(_\d+)?__")
            self.assertEqual(set(re.findall(r"https?://[^\"'\s<)]+", html)) - {"http://www.w3.org/2000/svg"}, set())

    def test_text_cannot_close_the_data_block(self) -> None:
        sheets = result_sheets({"가팀": 12})
        sheets[md.SHEET_MEMO].append(["한계", "</script><!--<script>alert(1)"])
        self.assertEqual(self.run_main(sheets), (0, ""))
        html = (self.dir / "dashboard.html").read_text("utf-8")
        self.assertEqual(embedded(html)["memo"][-1]["text"], "</script><!--<script>alert(1)")
        self.assertNotIn("alert(1)</", html)
        self.assertEqual(html.count("</script>"), 2)

    def test_id_check_catches_four_digit_ids(self) -> None:
        self.assertRegex("E1000", md.ANON_ID_RE)


class MergeSmallTest(unittest.TestCase):
    """Nobody may learn one small team's numbers from the share page, not even by subtraction."""

    def merged_names(self, sizes: dict[str, int]) -> list[str]:
        orgs = [{"org": o, "n": n, "small": n < 10, "counts": dict.fromkeys(md.TIERS, 0)} for o, n in sizes.items()]
        shown, merged = md.merge_small(orgs)
        names = merged["names"] if merged else []
        self.assertEqual(sorted(names + [o["org"] for o in shown]), sorted(sizes))
        return sorted(names)

    def test_cases(self) -> None:
        for label, sizes, expected in [
            ("no small team", {"a": 12, "b": 10}, []),
            ("two small teams reach ten", {"a": 12, "b": 4, "c": 8}, ["b", "c"]),
            ("one small team takes the next smallest", {"a": 12, "b": 11, "c": 8}, ["b", "c"]),
            ("two tiny teams under ten take one more", {"a": 12, "b": 11, "c": 3, "d": 2}, ["b", "c", "d"]),
            ("nothing left to add", {"a": 5}, ["a"]),
        ]:
            with self.subTest(label):
                self.assertEqual(self.merged_names(sizes), expected)


if __name__ == "__main__":
    unittest.main()
