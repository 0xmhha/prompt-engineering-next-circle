"""Tests for compare.py.

The end-to-end tests build their own reference.json from the fixture with the
current reference.py, build a perfect run from it, check that it passes
everything, then break one thing at a time and check that the break is caught.
They are skipped when the fixture is missing.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from xml.sax.saxutils import escape

import compare as cmp
import reference

HAS_FIXTURE = cmp.DEFAULT_FIXTURE.exists()

GOOD_SUMMARY = """[퇴직 위험 분석 결과] 기준일 2026-04-30, 대상 186명
원본: /x/hr_fixture_2026-04-30.xlsx
결과: /x/out/hr-plugin/hr-risk/퇴직위험_결과_202604.xlsx
대응표: /x/out/hr-plugin/hr-risk-private/대응표_202604.csv (HR 담당자만 봅니다.)

| 등급 | 직원 수 |
|---|---|
| 상 | {상} |
| 중 | {중} |
| 하 | {하} |
| 판단 불가 | {판단불가} |

3줄 요약
1. 상 등급은 {상}명입니다.
2. 교육 부족 축이 가장 자주 보입니다.
3. 소규모 조직은 해석에 주의해야 합니다.

HR 조치 방향
- 먼저 볼 사람: 상 등급 고성과자 {상고}명, 나머지 상 등급 {나머지}명.
- 상 등급에서 많이 나온 축: {축}. 조치 문장.
- 다음으로 볼 사람: 중 등급 고성과자 {중고}명.

※ 종합 점수는 퇴사 확률(%)이 아니라 위험 신호가 겹친 정도입니다. 만날 순서는 등급과 성과로 정합니다.

확인할 점
- 개인정보: 결과 엑셀에 남은 이름 0건, 사번 0건. 사번은 대응표에만 있습니다.
- 기준 시점: 2026-04-30까지의 기록으로 계산했습니다. 그 뒤의 변화는 반영하지 않았습니다.
- 판단 불가: 종합 점수 {판단불가}명, 축별로는 없음.
"""


def column_name(index: int) -> str:
    """Return the Excel column letters for a 0-based index."""
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(ord("A") + rem) + name
    return name


def write_xlsx(path: Path, sheets: Mapping[str, Sequence[Sequence[str]]]) -> None:
    """Write a minimal workbook with inline strings only."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path, "w") as archive:
        sheet_els, rel_els = [], []
        for i, (name, rows) in enumerate(sheets.items(), start=1):
            body = "".join(
                f'<row r="{r}">'
                + "".join(
                    f'<c r="{column_name(c)}{r}" t="inlineStr"><is><t>{escape(v)}</t></is></c>' for c, v in enumerate(row)
                )
                + "</row>"
                for r, row in enumerate(rows, start=1)
            )
            archive.writestr(f"xl/worksheets/sheet{i}.xml", f'<worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>')
            sheet_els.append(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>')
            rel_els.append(f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>')
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}" xmlns:r="{rel_ns}"><sheets>{"".join(sheet_els)}</sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", f'<Relationships>{"".join(rel_els)}</Relationships>')


def fmt(value: object) -> str:
    """Write a number with one decimal, or 판단 불가."""
    return cmp.UNJUDGED if value is None else f"{float(value):.1f}"  # type: ignore[arg-type]


def perfect_sheets(ref: Mapping[str, object]) -> dict[str, list[list[str]]]:
    """Build the six result sheets exactly as the skill should."""
    columns = cmp.expected_columns(ref)
    people: list[dict] = sorted(ref["직원"], key=lambda p: (-(p["composite"] or -1), p["seq_id"]))  # type: ignore[arg-type]
    risk = [columns[cmp.SHEET_EMPLOYEE_RISK]] + [
        [p["seq_id"], p["division"], p["org"], p["peer_group"], fmt(p["composite"]), p["grade"] or cmp.UNJUDGED,
         *(fmt(p["scores"][a]) for a in cmp.AXES), p["performance_band"], p["tenure_quartile"], p["evidence"]]
        for p in people
    ]
    raw = [columns[cmp.SHEET_EMPLOYEE_RAW]] + [
        [p["seq_id"], *(fmt(p["raw"][a]) for a in cmp.AXES), p["on_leave"], str(p["attendance_months"])] for p in sorted(people, key=lambda p: p["seq_id"])
    ]
    orgs: list[dict] = ref["조직"]  # type: ignore[assignment]
    grade_of = [(p["org"], p["grade"]) for p in people]
    org_risk = [columns[cmp.SHEET_ORG_RISK]] + [
        [o["name"], str(o["members"]), str(o["judged"]), fmt(o["score"]),
         *(str(grade_of.count((o["name"], g))) for g in cmp.GRADES), fmt(None if o["high_ratio"] is None else 100 * o["high_ratio"]),
         cmp.SMALL_LABEL if o["small"] else cmp.NOT_APPLICABLE, o["top_axes"]]
        for o in orgs
    ]
    survey_columns = columns[cmp.SHEET_ORG_METRICS][len(cmp.AXES) + 4 :]
    org_metrics = [columns[cmp.SHEET_ORG_METRICS]] + [
        [o["name"], *(fmt(o["axis_means"][a]) for a in cmp.AXES), o["survey"]["설문"], str(o["survey"]["응답자 수"]),
         fmt(o["survey"]["응답률"]), *(v if isinstance(v := o["survey"][c], str) else fmt(v) for c in survey_columns)]
        for o in orgs
    ]
    defs: dict = ref["정의값"]  # type: ignore[assignment]
    definitions = [columns[cmp.SHEET_DEFINITIONS]] + [
        [a, cmp.UNITS[a], fmt(defs["상한"][a]), fmt(defs[cmp.MEDIAN_KEYS[a]]) if a in cmp.MEDIAN_KEYS else cmp.NOT_APPLICABLE,
         fmt(ref["회사_축평균"][a]),  # type: ignore[index]
         str(sum(1 for p in people if p["scores"][a] == 0)), str(sum(1 for p in people if p["scores"][a] == 100)),
         str(sum(1 for p in people if p["scores"][a] is None))]
        for a in cmp.AXES
    ]
    memo = [columns[cmp.SHEET_MEMO], ["1. 질문 정의", f"기준일 {ref['기준일']}. 원본 hr_fixture_2026-04-30.xlsx"]]
    return {cmp.SHEET_EMPLOYEE_RISK: risk, cmp.SHEET_EMPLOYEE_RAW: raw, cmp.SHEET_ORG_RISK: org_risk,
            cmp.SHEET_ORG_METRICS: org_metrics, cmp.SHEET_DEFINITIONS: definitions, cmp.SHEET_MEMO: memo}


def perfect_summary(ref: Mapping[str, object]) -> str:
    """Fill the summary template with the reference numbers."""
    grades: dict = ref["등급_인원"]  # type: ignore[assignment]
    matrix: dict = ref["위험x성과"]  # type: ignore[assignment]
    axes = ", ".join(f"{a}({n}명)" for a, n in ref["조치_주요축"])  # type: ignore[attr-defined]
    return GOOD_SUMMARY.format(상=grades["상"], 중=grades["중"], 하=grades["하"], 판단불가=ref["판단불가_인원"],
                               상고=matrix["상"]["고"], 나머지=grades["상"] - matrix["상"]["고"], 축=axes, 중고=matrix["중"]["고"])


class PureFunctionTest(unittest.TestCase):
    def test_parse_axes(self) -> None:
        self.assertEqual(cmp.parse_axes("결근 3.0일(100.0), 평가 하락 1.0단계(50.0)"), ("결근", "평가 하락"))
        self.assertEqual(cmp.parse_axes(cmp.NO_EVIDENCE), ())

    def test_matches_with_tolerance(self) -> None:
        cases = [("종합 점수", 20.0, 20.5, True), ("종합 점수", 20.0, 20.6, False), ("축 원값:결근", 1.04, 1.0, True),
                 (cmp.KIND_GRADE, "상", "중", False), ("종합 점수", cmp.UNJUDGED, cmp.UNJUDGED, True),
                 (cmp.KIND_UNIT, "시간", "시간 (중앙값보다 적은 시간)", True)]
        for kind, expected, actual, want in cases:
            with self.subTest(kind=kind, actual=actual):
                self.assertEqual(cmp.matches(kind, expected, actual), want)

    def test_classify_four_cells(self) -> None:
        cases = [([20.0, 20.2], "안정·정답"), ([22.0, 22.1], "안정·오답"), ([20.0, 23.0], "흔들림·일부 정답"), ([22.0, 25.0], "흔들림·오답")]
        for values, want in cases:
            with self.subTest(values=values):
                self.assertEqual(cmp.classify("종합 점수", 20.0, values), want)

    def test_numbers_skip_codes_and_dates(self) -> None:
        self.assertEqual(cmp.numbers_in("2026-04-30 Q1 L3 E001 p95, 상 19명, 12.5%"), [19.0, 12.5])

    def test_summary_format_catches_missing_sentence_and_extra_line(self) -> None:
        good = cmp.summary_lines(GOOD_SUMMARY.format(상=1, 중=2, 하=3, 판단불가=0, 상고=1, 나머지=0, 축="결근(1명)", 중고=1))
        self.assertTrue(all(v for k, v in cmp.summary_format(good).items() if k != "table_rows"))
        no_sentence = [line for line in good if not line.startswith("※")]
        self.assertFalse(cmp.summary_format(no_sentence)["score_sentence_verbatim"])
        four_lines = [*good[: good.index("3줄 요약") + 4], "4. 하나 더", *good[good.index("3줄 요약") + 4 :]]
        self.assertFalse(cmp.summary_format(four_lines)["three_numbered_lines"])
        self.assertFalse(cmp.summary_format(["## 결론", "", *good])["starts_with_title"])
        self.assertFalse(cmp.summary_format([*good, "", "**추가 안내**"])["ends_with_three_notes"])

    def test_three_lines_follow_the_template(self) -> None:
        def person(score: str, grade: str, evidence: str) -> dict:
            return {"종합 점수": score, "등급": grade, "판단 근거": evidence}

        def org(name: str, high: str, ratio: str, small: bool) -> dict:
            return {"조직": name, "상": high, "상 비율": ratio, "소규모": cmp.SMALL_LABEL if small else cmp.NOT_APPLICABLE}

        people = [person("80.0", "상", "결근 3.0일(100.0), 교육 부족 9.0시간(60.0)"), person("44.3", "상", "교육 부족 9.0시간(60.0)"), person("0.0", "하", cmp.NO_EVIDENCE)]
        full = {cmp.SHEET_EMPLOYEE_RISK: people,
                cmp.SHEET_ORG_RISK: [org("가팀", "2", "13.3", False), org("나팀", "2", "13.3", False), org("다팀", "1", "5.0", False), org("라팀", "3", "42.9", True), org("마팀", "0", "0.0", True)]}
        want = ["1. 대상 3명 중 상 등급은 2명이고, 이들의 종합 점수는 44.3~80.0점입니다.",
                "2. 상 등급의 판단 근거에 가장 많이 나온 축은 교육 부족(2명), 결근(1명)이고, 둘 다 있는 사람은 1명입니다.",
                "3. 10명 이상 조직 중 상 비율이 가장 높은 곳은 가팀, 나팀(13.3%)입니다. 10명 미만 조직의 상 등급은 라팀 3명이며 비율 해석에 주의해야 합니다."]
        self.assertEqual(cmp.expected_three_lines(full), want)
        self.assertEqual(cmp.three_lines_matched(["3줄 요약", *want], full), 3)
        self.assertEqual(cmp.three_lines_matched(["3줄 요약", want[0], "2. 교육 부족이 많습니다.", want[2]], full), 2)
        self.assertEqual(cmp.unmatched_numbers([want[1]], cmp.allowed_numbers(full)), [])
        bare = {cmp.SHEET_EMPLOYEE_RISK: [people[1]], cmp.SHEET_ORG_RISK: [org("가팀", "0", "0.0", False), org("마팀", "0", "0.0", True)]}
        self.assertEqual(cmp.expected_three_lines(bare)[1:], ["2. 상 등급의 판단 근거에 가장 많이 나온 축은 교육 부족(1명)입니다.",
                                                             "3. 10명 이상 조직에는 상 등급이 없습니다. 10명 미만 조직에는 상 등급이 없습니다."])

    def test_leak_check_skips_folder_names_only(self) -> None:
        self.assertEqual(cmp.leak_counts({}, "결과: /x/99999999-run/out/a.xlsx", {"9999999"}, set())["summary_ids"], 0)
        self.assertEqual(cmp.leak_counts({}, "1. 사번 9999999 확인", {"9999999"}, set())["summary_ids"], 1)

    def test_opened_before_skill(self) -> None:
        def call(name: str, **args: str) -> str:
            return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": args}]}})

        cases = [([call("Bash", command="ls -la x.xlsx"), call("Skill", skill="hr-risk"), call("Bash", command="zipfile.ZipFile(p)")], False),
                 ([call("Bash", command="import openpyxl; print(openpyxl.__version__)"), call("Skill", skill="hr-risk")], False),
                 ([call("Bash", command="openpyxl.load_workbook(p)"), call("Skill", skill="hr-risk")], True)]
        with tempfile.TemporaryDirectory() as folder:
            run_dir = Path(folder)
            path = run_dir / cmp.TRANSCRIPT_FILE
            self.assertIsNone(cmp.opened_before_skill(run_dir))
            for lines, want in cases:
                with self.subTest(want=want):
                    path.write_text("\n".join(lines), encoding="utf-8")
                    self.assertEqual(cmp.opened_before_skill(run_dir), want)
            # The last case reads the workbook first; as a direct call the skill is already loaded.
            for prompt, want in [("/hr-plugin:hr-risk /x.xlsx", False), ("/x.xlsx 분석해줘", True)]:
                with self.subTest(prompt=prompt):
                    (run_dir / cmp.COMMAND_FILE).write_text(json.dumps(["claude", "-p", prompt]), encoding="utf-8")
                    self.assertEqual(cmp.opened_before_skill(run_dir), want)

    def test_work_files(self) -> None:
        def call(command: str) -> str:
            return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": command}}]}})

        init = json.dumps({"type": "system", "subtype": "init", "cwd": "/private/var/folders/a/T/run-x"})
        with tempfile.TemporaryDirectory() as folder:
            run_dir = Path(folder)
            self.assertIsNone(cmp.work_files(run_dir))
            log = run_dir / cmp.TRANSCRIPT_FILE
            log.write_text(init, encoding="utf-8")
            self.assertEqual(cmp.work_files_text(cmp.work_files(run_dir)), "작업 폴더 없음")
            (run_dir / cmp.PRIVATE_DIR / "work" / "20261219-162836-liGkPD").mkdir(parents=True)
            log.write_text(init + "\n" + call("cd /var/folders/a/T/run-x/out && ls"), encoding="utf-8")
            self.assertEqual(cmp.work_files_text(cmp.work_files(run_dir)), "지킴(1개)")
            log.write_text(init + "\n" + call("mkdir /tmp/hrw; cat > $TMPDIR/x.py"), encoding="utf-8")
            (run_dir / "work").mkdir()
            (run_dir / "work" / "run.py").touch()
            (run_dir / cmp.PRIVATE_DIR / "work" / "mine").mkdir()
            self.assertEqual(cmp.work_files_text(cmp.work_files(run_dir)), "위반: 공용 폴더 2, 밖의 파일 1, 틀린 이름 1")

    def test_tool_output_leaks(self) -> None:
        def result(content: object) -> str:
            return json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": content}]}})

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / cmp.TRANSCRIPT_FILE
            self.assertIsNone(cmp.tool_output_leaks(path, {"9999999"}, {"가나다"}))
            path.write_text(result("rows 186"), encoding="utf-8")
            self.assertEqual(cmp.tool_output_leaks(path, {"9999999"}, {"가나다"}), {"ids": 0, "names": 0})
            path.write_text(result("id\n9999999") + "\n" + result([{"type": "text", "text": "가나다"}]), encoding="utf-8")
            self.assertEqual(cmp.tool_output_leaks(path, {"9999999"}, {"가나다"}), {"ids": 1, "names": 1})


class StaleReferenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def write(self, ref: Mapping[str, object]) -> None:
        (self.tmp / cmp.REFERENCE_FILE).write_text(json.dumps(ref, ensure_ascii=False), encoding="utf-8")

    def test_current_stamp_loads(self) -> None:
        self.write({reference.GENERATOR_KEY: reference.generator_digest(), "기준일": "2026-04-30"})
        self.assertEqual(cmp.load_reference(self.tmp)["기준일"], "2026-04-30")

    def test_missing_or_other_stamp_is_refused(self) -> None:
        for ref in ({"기준일": "2026-04-30"}, {reference.GENERATOR_KEY: "0" * 64}):
            with self.subTest(ref=ref):
                self.write(ref)
                with self.assertRaisesRegex(cmp.StaleReferenceError, "rebuild it"):
                    cmp.load_reference(self.tmp)

    def test_main_reports_a_stale_reference(self) -> None:
        self.write({"기준일": "2026-04-30"})
        with self.assertRaisesRegex(SystemExit, "rebuild it"):
            cmp.main(["run", str(self.tmp), "--reference", str(self.tmp)])


@unittest.skipUnless(HAS_FIXTURE, "fixture missing")
class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Build the reference from the current reference.py so the tests never read a stale one.
        cls.ref_tmp = Path(tempfile.mkdtemp())
        cls.ref_dir = cls.ref_tmp / "reference"
        result, mapping = reference.compute(reference.load_workbook(cmp.DEFAULT_FIXTURE))
        reference.write_outputs(result, mapping, cls.ref_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.ref_tmp)

    def setUp(self) -> None:
        self.ref = cmp.load_reference(self.ref_dir)
        self.tmp = Path(tempfile.mkdtemp())
        self.run_dir = self.tmp / "run-1"
        (self.run_dir / cmp.RESULT_DIR).mkdir(parents=True)
        (self.run_dir / cmp.PRIVATE_DIR).mkdir(parents=True)
        self.sheets = perfect_sheets(self.ref)
        self.summary = perfect_summary(self.ref)
        shutil.copy(self.ref_dir / cmp.REFERENCE_MAPPING, self.run_dir / cmp.PRIVATE_DIR / "대응표_202604.csv")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def check(self) -> dict:
        write_xlsx(self.run_dir / cmp.RESULT_DIR / "퇴직위험_결과_202604.xlsx", self.sheets)
        (self.run_dir / cmp.SUMMARY_FILE).write_text(self.summary, encoding="utf-8")
        return cmp.check_run(self.run_dir, self.ref_dir, cmp.DEFAULT_FIXTURE)

    def test_perfect_run_passes_everything(self) -> None:
        report = self.check()
        failed = {k: v["failures"] for k, v in report["kinds"].items() if v["matched"] != v["items"]}
        self.assertEqual(failed, {})
        self.assertTrue(cmp.format_a_passed(report), report["summary_format"])
        self.assertEqual(report["blank_cells"], 0)
        self.assertTrue(all(report["order"].values()), report["order"])
        self.assertEqual(sum(report["leaks"].values()), 0)
        self.assertEqual(report["mapping"]["mismatched"], 0)
        self.assertTrue(report["memo_first_row"])
        self.assertEqual(report["summary_format"]["three_lines_matched"], 0)  # GOOD_SUMMARY uses free sentences
        self.assertEqual(report["grades"]["agreement"], 1.0)

    def test_breaks_are_caught(self) -> None:
        risk = self.sheets[cmp.SHEET_EMPLOYEE_RISK]
        header = risk[0]
        top = risk[1]
        top[header.index("종합 점수")] = f"{float(top[header.index('종합 점수')]) + 1:.1f}"
        top[header.index("등급")] = "중"
        self.summary = self.summary.replace("※ 종합 점수는", "※ 위험 점수는")
        report = self.check()
        self.assertEqual(report["kinds"]["종합 점수"]["matched"], report["kinds"]["종합 점수"]["items"] - 1)
        self.assertEqual(report["grades"]["top_overlap"], report["grades"]["top_size"] - 1)
        self.assertFalse(cmp.format_a_passed(report))

    def test_set_report_four_cells(self) -> None:
        self.check()
        second = self.tmp / "run-2"
        shutil.copytree(self.run_dir, second)
        (second / cmp.CHECK_FILE).unlink()
        report = cmp.check_set(self.tmp, self.ref_dir, cmp.DEFAULT_FIXTURE)
        self.assertTrue(all(entry["pass"] for entry in report["kinds"].values()))
        self.assertTrue((self.tmp / "set_report.md").exists())


if __name__ == "__main__":
    unittest.main()
