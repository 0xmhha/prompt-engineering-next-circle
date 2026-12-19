"""Tests for the hr-risk input check: each kind of damage must get the right verdict.

The workbook here is invented (four people), so the tests run without the fixture.
"""

from __future__ import annotations

import copy
import datetime as dt
import subprocess
import sys
import tempfile
import unittest
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

import compare

SKILL_REFERENCES = compare.HERE.parents[1] / "plugins" / "hr-plugin-pure" / "hr-risk" / "references"
SCRIPT = SKILL_REFERENCES / "check_input.py"
PEOPLE = ("9000001", "9000002", "9000003", "9000004")
NAMES = ("가나다", "라마바", "사아자", "차카타")
EXIT = {0: "통과", 3: "확인 필요", 4: "멈춤"}

Sheets = dict[str, list[dict[str, object]]]


def serial(text: str) -> int:
    return (dt.date.fromisoformat(text) - dt.date(1899, 12, 30)).days


def write_workbook(path: Path, sheets: Sheets) -> None:
    """Write records as a minimal workbook: numbers as numbers, None as no cell."""
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path, "w") as book:
        for i, rows in enumerate(sheets.values(), 1):
            header = list(dict.fromkeys(k for row in rows for k in row))
            lines = []
            for n, values in enumerate([header, *([row.get(k) for k in header] for row in rows)], 1):
                cells = [
                    f'<c r="{chr(65 + c)}{n}"><v>{v}</v></c>' if isinstance(v, (int, float)) else f'<c r="{chr(65 + c)}{n}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>'
                    for c, v in enumerate(values) if v is not None
                ]
                lines.append(f'<row r="{n}">{"".join(cells)}</row>')
            book.writestr(f"xl/worksheets/sheet{i}.xml", f'<worksheet xmlns="{main}"><sheetData>{"".join(lines)}</sheetData></worksheet>')
        names = "".join(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(sheets, 1))
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>{names}</sheets></workbook>')
        links = "".join(f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
        book.writestr("xl/_rels/workbook.xml.rels", f"<Relationships>{links}</Relationships>")


def clean() -> Sheets:
    """Build a small workbook that meets the spec, with records on and after the base date."""
    sheets: Sheets = {
        "v_employees_current": [
            {"employee_id": p, "as_of": serial("2026-04-30"), "name": n, "division_name": "본부", "org_unit_name": "한빛팀" if i < 2 else "바다 팀",
             "grade_title": "L1", "employment_status": "재직", "hire_date": serial("2020-01-02"), "tenure_years": 6.3}
            for i, (p, n) in enumerate(zip(PEOPLE, NAMES, strict=True))
        ],
        "hr_performance_reviews": [
            {"review_id": f"RV-{p}-{c}", "employee_id": p, "cycle_id": c, "status": "확정", "self_score": 4, "final_rating": "B", "finalized_at": serial(d)}
            for p in PEOPLE for c, d in (("2025-H1", "2025-07-20"), ("2025-H2", "2026-01-20"), ("2026-H1", "2026-07-20"))
        ],
        "hr_training_enrollments": [{"enrollment_id": f"TE-{p}-0", "employee_id": p, "status": "수료", "completed_at": serial("2026-04-30"), "hours": 8} for p in PEOPLE],
        "hr_personnel_actions": [{"employee_id": p, "effective_date": serial(d), "action_type": a} for p in PEOPLE for a, d in (("입사", "2020-01-02"), ("승진", "2024-01-01"))],
        "v_attendance_monthly": [{"employee_id": p, "pay_month": m, "scheduled_days": 21, "attended_days": 20, "absent_days": 1} for p in PEOPLE for m in ("2026-03", "2026-04", "2026-05")],
        "hr_surveys": [{"survey_id": "SV", "closed_at": serial("2026-03-31")}],
        "hr_survey_questions": [{"survey_id": "SV", "question_id": "Q1", "seq": 1, "dimension": "몰입", "scale": "likert5"}],
        "hr_survey_responses": [{"survey_id": "SV", "employee_id": p, "status": "응답"} for p in PEOPLE],
        "hr_survey_answers": [{"question_id": "Q1", "employee_id": p, "value": 4} for p in PEOPLE],
    }
    return sheets


def put(sheet: str, row: int, column: str, value: object) -> Callable[[Sheets], None]:
    def damage(sheets: Sheets) -> None:
        sheets[sheet][row][column] = value
    return damage


def put_all(sheet: str, column: str, value: object) -> Callable[[Sheets], None]:
    def damage(sheets: Sheets) -> None:
        for record in sheets[sheet]:
            record[column] = value
    return damage


def rename(sheet: str, old: str, new: str) -> Callable[[Sheets], None]:
    def damage(sheets: Sheets) -> None:
        sheets[sheet] = [{new if k == old else k: v for k, v in r.items()} for r in sheets[sheet]]
    return damage


def drop(*names: str) -> Callable[[Sheets], None]:
    def damage(sheets: Sheets) -> None:
        for name in names:
            del sheets[name]
    return damage


def repeat(sheet: str, **changes: object) -> Callable[[Sheets], None]:
    def damage(sheets: Sheets) -> None:
        sheets[sheet].append({**sheets[sheet][0], **changes})
    return damage


STAFF, REVIEWS, TRAINING, ACTIONS, ATTENDANCE = list(clean())[:5]
CASES: list[tuple[str, Callable[[Sheets], None], str, str]] = [
    ("clean", lambda s: None, "통과", "기준일: 2026-04-30"),
    ("blank after a label is trimmed", put(ACTIONS, 1, "action_type", "승진 "), "통과", "빈칸 1칸"),
    ("identical rows are merged", repeat(TRAINING), "통과", "중복 1행"),
    ("new sheet", lambda s: s.update({"신규시트": [{"a": 1}]}), "통과", "새 시트 `신규시트`"),
    ("new column", put_all(ATTENDANCE, "remote_days", 3), "통과", "규격에 없는 열 `remote_days`"),
    ("bad label after the base date", put(REVIEWS, 2, "final_rating", "x"), "통과", "기준일 뒤의 기록 4건"),
    ("misspelled label", put(ACTIONS, 1, "action_type", "승짐"), "멈춤", "`action_type`: 허용 값"),
    ("misspelled status", put(REVIEWS, 0, "status", "확졍"), "멈춤", "`status`: 허용 값"),
    ("lower-case rating", put(REVIEWS, 0, "final_rating", "a"), "멈춤", "`final_rating`: 허용 값"),
    ("spaces inside a team name", put(STAFF, 0, "org_unit_name", "한빛 팀"), "멈춤", "띄어쓰기나 대소문자만 다른"),
    ("same key, different content", repeat(TRAINING, hours=2), "멈춤", "내용이 다른 기록 2건"),
    ("number as text", put(TRAINING, 0, "hours", "8시간"), "멈춤", "숫자(으)로 읽을 수 없는"),
    ("month without zero", put(ATTENDANCE, 0, "pay_month", "2026-4"), "멈춤", "년월(으)로 읽을 수 없는"),
    ("hired after the base date", put(STAFF, 0, "hire_date", serial("2026-05-02")), "멈춤", "기준일 뒤에 입사한"),
    ("blank employee ID", put(ACTIONS, 0, "employee_id", None), "멈춤", "`employee_id`: 빈칸 1건"),
    ("left person on the list", put(STAFF, 0, "employment_status", "퇴직"), "멈춤", "`employment_status`: 허용 값"),
    ("no staff sheet", drop(STAFF), "멈춤", "대상과 기준일을 정할 수 없다"),
    ("too few axes left", drop(REVIEWS, TRAINING), "멈춤", "축이 2개뿐"),
    ("sheet removed", drop(TRAINING), "확인 필요", "모든 직원의 교육 부족"),
    ("column renamed", rename(ATTENDANCE, "absent_days", "absence_days"), "확인 필요", "이름만 바뀐 것인지"),
    ("blank absence", put(ATTENDANCE, 0, "absent_days", None), "확인 필요", "그 직원 1명의 결근"),
    ("blank self score", put(REVIEWS, 0, "self_score", None), "확인 필요", "그 직원 1명의 자기평가 괴리"),
    ("absence 1 typed as 11", put(ATTENDANCE, 0, "absent_days", 11), "확인 필요", "근무 예정일에서"),
    ("hours 16 typed as 160", put(TRAINING, 0, "hours", 160), "확인 필요", "0.5~40 밖의 값"),
    ("attendance of the base month missing", lambda s: s.update({ATTENDANCE: [r for r in s[ATTENDANCE] if r["pay_month"] != "2026-04"]}), "확인 필요", "마지막으로 쓸 급여월(2026-04)의 근태가 없다"),
    ("mid-month base date leaves that month out", put_all(STAFF, "as_of", serial("2026-04-15")), "통과", "2026-03 급여월 뒤의 기록 8건"),
    ("blank as_of", put(STAFF, 0, "as_of", None), "확인 필요", "기준일: 정할 수 없음"),
    ("mixed as_of", put(STAFF, 0, "as_of", serial("2026-03-31")), "확인 필요", "기준일: 정할 수 없음"),
]


class CheckInputTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "input.xlsx"

    def run_check(self, damage: Callable[[Sheets], None], *options: str) -> tuple[str, str]:
        sheets = copy.deepcopy(clean())
        damage(sheets)
        write_workbook(self.path, sheets)
        done = subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.path), *options], capture_output=True, text=True, check=False)
        self.assertIn(done.returncode, EXIT, done.stderr)
        return EXIT[done.returncode], done.stdout

    def test_verdict_for_each_damage(self) -> None:
        for name, damage, verdict, message in CASES:
            with self.subTest(name):
                got, output = self.run_check(damage)
                self.assertEqual(got, verdict, output)
                self.assertTrue(output.startswith(f"판정: {verdict}\n"))
                self.assertIn(message, output)

    def test_output_never_shows_cell_values(self) -> None:
        shifted = put(REVIEWS, 0, "status", f"{NAMES[0]} {PEOPLE[0]}")
        for _, damage, _, _ in [*CASES, ("name in a label column", shifted, "", "")]:
            _, output = self.run_check(damage)
            for secret in (*PEOPLE, *NAMES):
                self.assertNotIn(secret, output)

    def test_date_from_the_user(self) -> None:
        blank = put_all(STAFF, "as_of", None)
        self.assertEqual(self.run_check(blank, "--as-of", "2026-04-30")[0], "통과")
        self.assertEqual(self.run_check(lambda s: None, "--as-of", "2026-03-31")[0], "확인 필요")

    def test_unreadable_file_stops(self) -> None:
        self.path.write_text("not a workbook", encoding="utf-8")
        done = subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.path)], capture_output=True, text=True, check=False)
        self.assertEqual(EXIT[done.returncode], "멈춤")

    @unittest.skipUnless(compare.DEFAULT_FIXTURE.exists(), "fixture missing")
    def test_fixture_passes(self) -> None:
        done = subprocess.run([sys.executable, "-I", str(SCRIPT), str(compare.DEFAULT_FIXTURE)], capture_output=True, text=True, check=False)
        self.assertEqual(EXIT[done.returncode], "통과", done.stdout)


if __name__ == "__main__":
    unittest.main()
