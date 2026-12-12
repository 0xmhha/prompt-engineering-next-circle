"""Tests of make_dashboard (DASHBOARD_PLAN.md, section 13). Standard library only.

Run from the skill folder:
    python3 -B -m unittest discover -s tests -v

Every input is built in a temporary folder from the committed synthetic HR workbook
(tests/build_inputs.py). The browser test runs only when Node and Chrome are present.
"""

import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

import build_inputs  # noqa: E402
import make_dashboard  # noqa: E402
from indicators import Person, compute  # noqa: E402
from inputs import month_from_name, read_hr_workbook, read_result  # noqa: E402
from render import _monthly, build_payload, ratio_text  # noqa: E402
from share_check import scan_page  # noqa: E402

PSEUDONYM = re.compile(r"\bP-\d+\b")
EXTERNAL = re.compile(r"https?://(?!www\.w3\.org/2000/svg)")


def run(*args: str) -> tuple[int, str, str]:
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = make_dashboard.main(["build", *args])
    return int(code), out.getvalue(), err.getvalue()


class DashboardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="dash-test-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def inputs(self, name: str = "run", **kwargs) -> Path:
        return build_inputs.build(self.tmp / name, **kwargs)

    def pages(self, result: Path) -> tuple[Path, Path]:
        return result.parent / "dashboard_share_202604.html", result.parent / "private" / "dashboard_202604.html"

    # ---- the indicators agree with the analysis skill's expected values (plugin PLAN.md) ----
    def test_recomputed_grades_match_the_expected_values(self) -> None:
        comp = compute(read_hr_workbook(build_inputs.FIXTURE))
        self.assertEqual(Counter(p.grade for p in comp.people.values()), Counter({"상": 18, "중": 57, "하": 99}))
        self.assertEqual((comp.not_scored, comp.dropped_attendance_rows, comp.dropped_review_rows), (12, 532, 161))

    def test_nine_month_window_ends_at_the_reference_month(self) -> None:
        comp = compute(read_hr_workbook(build_inputs.FIXTURE))
        self.assertEqual(comp.months[0], "2025-08")
        self.assertEqual(comp.months[-1], "2026-04")
        self.assertEqual(len(comp.months), 9)
        self.assertTrue(all(m <= "2026-04" for p in comp.people.values() for m in p.monthly))

    def test_ratio_is_one_decimal_half_up(self) -> None:
        cases = {(9, 177): "5.1", (2, 6): "33.3", (0, 3): "0.0", (2, 4): "50.0", (0, 0): "계산 불가"}
        for (high, total), text in cases.items():
            self.assertEqual(ratio_text(high, total), text)

    def test_course_file_name_is_accepted(self) -> None:
        self.assertEqual(month_from_name(Path("퇴직위험_결과_202604.xlsx")), "202604")
        self.assertIsNone(month_from_name(Path("result.xlsx")))

    # ---- builds ----
    def test_named_and_share_versions(self) -> None:
        result = self.inputs()
        code, out, err = run("--result", str(result), "--input", str(result.parent / build_inputs.FIXTURE.name))
        self.assertEqual(code, 0, err)
        self.assertIn("대조 검사: 통과, 174명", out)
        share, hr = self.pages(result)
        self.assertEqual(stat.S_IMODE(hr.stat().st_mode), 0o600)
        share_text, hr_text = share.read_text(encoding="utf-8"), hr.read_text(encoding="utf-8")
        hr_book = read_hr_workbook(build_inputs.FIXTURE)
        self.assertEqual(scan_page("share", share_text, names=[e["name"] for e in hr_book.employees],
                                   employee_numbers=[e["employee_id"] for e in hr_book.employees],
                                   pseudonyms_allowed=False), [])
        self.assertIsNone(PSEUDONYM.search(share_text))
        self.assertIsNone(EXTERNAL.search(share_text))
        self.assertIsNone(EXTERNAL.search(hr_text))
        self.assertRegex(share_text, r"전체 인원 174명 · 상 18명 · 중 57명 · 하 99명 · 미분류 0명 · 고위험 비율 10\.3%")
        self.assertRegex(share_text, r"기준일 2026-04-30 · 대상 아님 12명")
        self.assertIn('"version":"named"', hr_text)
        self.assertNotIn('"people"', share_text)
        # The team grade counts are plain HTML too, so a viewer that blocks scripts still shows them.
        static = re.sub(r"<script.*?</script>", "", share_text, flags=re.S)
        self.assertIn('<table class="static-teams">', static)
        self.assertRegex(static, r'<tr class="avg"><td>전체</td><td class="num">174</td><td class="num">18</td>'
                                 r'<td class="num">57</td><td class="num">99</td><td class="num">0</td></tr>')

    def test_a_changed_grade_stops_the_build(self) -> None:
        result = self.inputs(break_one=True)
        code, out, err = run("--result", str(result), "--input", str(result.parent / build_inputs.FIXTURE.name))
        self.assertEqual(code, 3)
        self.assertIn("등급이 다른 사람 1", err)
        self.assertFalse(any(result.parent.rglob("*.html")))
        self.assertIsNone(PSEUDONYM.search(err))

    def test_result_alone_gives_a_pseudonymous_hr_version(self) -> None:
        result = self.inputs(with_hr=False)
        code, out, _ = run("--result", str(result))
        self.assertEqual(code, 0)
        self.assertIn("HR용(가명)", out)
        self.assertIn("원본 인사 엑셀이 없어 표시하지 않습니다", out)
        share, hr = self.pages(result)
        self.assertIn('"version":"pseudonymous"', hr.read_text(encoding="utf-8"))
        self.assertIsNone(PSEUDONYM.search(share.read_text(encoding="utf-8")))

    def test_missing_summary_is_shown_with_its_reason(self) -> None:
        result = self.inputs(with_hr=False, with_summary=False)
        code, _, _ = run("--result", str(result))
        self.assertEqual(code, 0)
        self.assertIn("요약 시트가 없어", self.pages(result)[0].read_text(encoding="utf-8"))

    def test_hr_workbook_needs_the_summary_sheet(self) -> None:
        result = self.inputs(with_summary=False)
        code, _, err = run("--result", str(result), "--input", str(result.parent / build_inputs.FIXTURE.name))
        self.assertEqual(code, 2)
        self.assertIn("요약", err)

    def test_month_must_match_the_reference_date(self) -> None:
        result = self.inputs(with_hr=False)
        code, _, err = run("--result", str(result), "--month", "202605")
        self.assertEqual(code, 2)
        self.assertIn("연월이 다릅니다", err)

    def test_id_map_of_another_run_is_refused(self) -> None:
        result = self.inputs()
        id_map = result.parent / "private" / "id_map.csv"
        id_map.write_text("".join(id_map.read_text(encoding="utf-8").splitlines(keepends=True)[:-1]), encoding="utf-8")
        code, _, err = run("--result", str(result), "--input", str(result.parent / build_inputs.FIXTURE.name))
        self.assertEqual(code, 2)
        self.assertIn("가명 대응표", err)

    def test_existing_pages_need_overwrite(self) -> None:
        result = self.inputs(with_hr=False)
        self.assertEqual(run("--result", str(result))[0], 0)
        self.assertEqual(run("--result", str(result))[0], 2)
        self.assertEqual(run("--result", str(result), "--overwrite")[0], 0)

    def test_output_inside_a_plugin_is_refused(self) -> None:
        plugin = self.tmp / "plugin"
        (plugin / ".claude-plugin").mkdir(parents=True)
        (plugin / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
        result = build_inputs.build(plugin / "fixtures", with_hr=False)
        code, _, err = run("--result", str(result))
        self.assertEqual(code, 2)
        self.assertIn("플러그인", err)

    # ---- privacy rules ----
    def test_share_scan_finds_each_kind(self) -> None:
        page = '<svg xmlns="http://www.w3.org/2000/svg"></svg>'
        self.assertEqual(scan_page("x", page, pseudonyms_allowed=False), [])
        self.assertEqual(scan_page("x", page + " P-001", pseudonyms_allowed=False), ["x: 가명ID"])
        self.assertEqual(scan_page("x", page + ' <img src="//cdn">', pseudonyms_allowed=False), ["x: 외부 주소"])
        self.assertEqual(scan_page("x", "사번 1234567", employee_numbers=["1234567"], pseudonyms_allowed=False), ["x: 사번"])
        self.assertEqual(scan_page("x", "12345678", employee_numbers=["1234567"], pseudonyms_allowed=False), [])
        self.assertEqual(scan_page("x", "홍길동", names=["홍길동"], pseudonyms_allowed=False), ["x: 이름"])

    def test_small_teams_are_hidden_on_the_share_version(self) -> None:
        rows = [["가명ID", "본부", "팀", "점수", "등급", "근거"],
                ["P-001", "A본부", "작은팀", 3, "상", "평가 하락, 근속 2년 이상, 낮은 인상률"],
                ["P-002", "A본부", "작은팀", 1, "하", "근속 2년 이상"],
                ["P-003", "B본부", "큰팀", 2, "중", "평가 하락, 근속 2년 이상"],
                ["P-004", "B본부", "큰팀", 0, "하", ""],
                ["P-005", "B본부", "큰팀", 1, "하", "근속 2년 이상"]]
        path = self.tmp / "퇴직위험결과_202604.xlsx"
        build_inputs.write_xlsx(path, {"직원": rows})
        result = read_result(path)
        share = {t["team"]: t for t in build_payload("share", result, None, None, None)["teams"]}
        hr = {t["team"]: t for t in build_payload("pseudonymous", result, None, None, None)["teams"]}
        self.assertTrue(share["작은팀"]["hidden"])
        self.assertIsNone(share["작은팀"]["grades"])
        self.assertEqual(share["큰팀"]["grades"]["하"], 2)
        self.assertFalse(hr["작은팀"]["hidden"])

    def test_team_months_under_three_people_are_left_out(self) -> None:
        people = [Person(str(i), "", "A", "T", monthly={"2026-03": 10.0, "2026-04": 5.0} if i < 3 else {"2026-04": 5.0})
                  for i in range(4)]
        values, counts = _monthly(people, ["2026-03", "2026-04"])
        self.assertEqual(counts, [3, 4])
        self.assertEqual(values, [10.0, 5.0])
        values, _ = _monthly(people[:2], ["2026-03", "2026-04"])
        self.assertEqual(values, [None, None])

    # ---- filters in a real browser ----
    def test_filters_change_counts_but_not_scores(self) -> None:
        if not shutil.which("node"):
            self.skipTest("Node is not installed")
        result = self.inputs()
        self.assertEqual(run("--result", str(result), "--input", str(result.parent / build_inputs.FIXTURE.name))[0], 0)
        for page in self.pages(result):
            proc = subprocess.run(["node", str(HERE / "browser_check.mjs"), str(page)],
                                  capture_output=True, text=True, timeout=120)
            if proc.returncode == 77:
                self.skipTest("Chrome is not installed")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
