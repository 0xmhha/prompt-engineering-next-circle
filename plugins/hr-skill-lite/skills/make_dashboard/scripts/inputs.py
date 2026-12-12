"""Read the three inputs: the result workbook, the pseudonym map and the HR workbook.

Only the sheets and columns of DASHBOARD_PLAN.md section 6 are read. Error
messages name sheets, columns and counts, never a cell value, because a cell of
the HR workbook or of id_map.csv can hold a name or an employee number.
"""

import csv
import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from errors import InputRejected
from xlsx_read import Grid, WorkbookError, read_grids

__all__ = [
    "GRADES",
    "HrWorkbook",
    "Result",
    "ResultRow",
    "month_from_name",
    "read_hr_workbook",
    "read_id_map",
    "read_result",
    "to_date",
]

GRADES: Final = ("상", "중", "하")
UNCLASSIFIED: Final = "미분류"
_PSEUDONYM: Final = re.compile(r"P-\d{3,}")
_YYYYMM: Final = re.compile(r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(?!\d)")
_EXCEL_EPOCH: Final = dt.date(1899, 12, 30)
_NUMBER: Final = re.compile(r"-?\d+(?:\.\d+)?")

RESULT_COLUMNS: Final = ("가명ID", "본부", "팀", "점수", "등급", "근거")
# The 요약 label 기준일 인원 was 전체 인원 before 2026-12-12; both are read.
_SUMMARY_ALIASES: Final = {"전체 인원": "기준일 인원"}

HR_COLUMNS: Final = {
    "v_employees_current": (
        "employee_id", "name", "division_name", "org_unit_name",
        "employment_status", "contract_end_date", "as_of",
    ),
    "v_attendance_monthly": ("employee_id", "pay_month", "overtime_hours"),
    "hr_performance_reviews": ("employee_id", "cycle_id", "final_rating", "finalized_at"),
    "hr_compensation_history": (
        "employee_id", "effective_from", "change_pct", "base_annual_krw10k", "band_min_krw10k", "band_max_krw10k",
    ),
    "hr_training_enrollments": ("employee_id", "completed_at"),
}


@dataclass(frozen=True, slots=True)
class ResultRow:
    """One row of the 직원 sheet. grade is 상, 중, 하 or 미분류 (a blank grade)."""

    pid: str
    division: str
    team: str
    score: int | None
    grade: str
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Result:
    """The result workbook of analyze-hr-attrition-risk."""

    path: Path
    rows: tuple[ResultRow, ...]
    summary: dict[str, str] | None  # 요약 sheet: label -> text; None when the sheet is missing

    def summary_date(self) -> dt.date | None:
        if self.summary is None:
            return None
        return to_date(self.summary.get("기준일"))

    def summary_int(self, label: str) -> int | None:
        if self.summary is None:
            return None
        text = (self.summary.get(label) or "").replace(",", "").replace("명", "").replace("행", "").strip()
        return int(float(text)) if _NUMBER.fullmatch(text) else None


@dataclass(frozen=True, slots=True)
class HrWorkbook:
    """The five sheets of the HR workbook that the indicators need, as records."""

    path: Path
    employees: list[dict[str, str | None]]
    attendance: list[dict[str, str | None]]
    reviews: list[dict[str, str | None]]
    compensation: list[dict[str, str | None]]
    training: list[dict[str, str | None]]


def to_date(value: str | None) -> dt.date | None:
    """Excel serial number, ISO date or ISO date-time text -> date; anything else -> None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if _NUMBER.fullmatch(text):
        return _EXCEL_EPOCH + dt.timedelta(days=int(float(text)))
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def month_from_name(path: Path) -> str | None:
    """Return the one six-digit YYYYMM in the file name, or None when there is none or several."""
    found = {"".join(m.groups()) for m in _YYYYMM.finditer(path.stem)}
    return found.pop() if len(found) == 1 else None


def _workbook(path: Path, only: set[str]) -> dict[str, Grid]:
    if not path.is_file():
        raise InputRejected(f"파일이 없습니다: {path}")
    try:
        return read_grids(path, only=only)
    except WorkbookError as err:
        raise InputRejected(str(err)) from err


def _records(grid: Grid, sheet: str, columns: tuple[str, ...], file_label: str) -> list[dict[str, str | None]]:
    if not grid:
        raise InputRejected(f"{file_label}의 '{sheet}' 시트가 비어 있습니다.")
    header = [(cell or "").strip() for cell in grid[0]]
    missing = [c for c in columns if c not in header]
    if missing:
        raise InputRejected(f"{file_label}의 '{sheet}' 시트에 열이 없습니다: {', '.join(missing)}")
    index = {c: header.index(c) for c in columns}
    records = []
    for row in grid[1:]:
        if not any(cell not in (None, "") for cell in row):
            continue
        records.append({c: (row[i].strip() if i < len(row) and row[i] is not None else None) for c, i in index.items()})
    return records


def read_result(path: Path) -> Result:
    """Read 직원 (required) and 요약 (optional) of the result workbook.

    Raises:
        InputRejected: the file or the 직원 sheet or one of its columns is missing,
            or a cell holds a value the analysis never writes.
    """
    sheets = _workbook(path, {"직원", "요약"})
    if "직원" not in sheets:
        raise InputRejected("결과 엑셀에 '직원' 시트가 없습니다. analyze-hr-attrition-risk의 결과인지 확인하세요.")
    rows: list[ResultRow] = []
    bad_pid = bad_score = bad_grade = 0
    for rec in _records(sheets["직원"], "직원", RESULT_COLUMNS, "결과 엑셀"):
        pid = rec["가명ID"] or ""
        score_text = rec["점수"] or ""
        grade = rec["등급"] or ""
        if not _PSEUDONYM.fullmatch(pid):
            bad_pid += 1
        if score_text and not re.fullmatch(r"\d+", score_text):
            bad_score += 1
        if grade and grade not in GRADES:
            bad_grade += 1
        reasons = tuple(r.strip() for r in (rec["근거"] or "").split(",") if r.strip())
        rows.append(ResultRow(
            pid=pid,
            division=rec["본부"] or "(본부 없음)",
            team=rec["팀"] or "(팀 없음)",
            score=int(score_text) if score_text.isdigit() else None,
            grade=grade or UNCLASSIFIED,
            reasons=reasons,
        ))
    problems = [
        f"가명ID가 P-001 형식이 아닌 행 {bad_pid}개" if bad_pid else "",
        f"점수가 정수가 아닌 행 {bad_score}개" if bad_score else "",
        f"등급이 상, 중, 하, 빈칸이 아닌 행 {bad_grade}개" if bad_grade else "",
    ]
    if any(problems):
        raise InputRejected("결과 엑셀 '직원' 시트: " + ", ".join(p for p in problems if p))
    if len({r.pid for r in rows}) != len(rows):
        raise InputRejected("결과 엑셀 '직원' 시트에 같은 가명ID가 두 번 이상 있습니다.")

    summary = None
    if "요약" in sheets and sheets["요약"]:
        summary = {}
        for row in sheets["요약"][1:]:
            if row and row[0]:
                label = _SUMMARY_ALIASES.get(row[0].strip(), row[0].strip())
                summary[label] = (row[1] if len(row) > 1 and row[1] is not None else "").strip()
        # A 기준일 written as an Excel serial number reads as a number; keep it as ISO text.
        if summary.get("기준일") and to_date(summary["기준일"]):
            summary["기준일"] = to_date(summary["기준일"]).isoformat()
    return Result(path=path, rows=tuple(rows), summary=summary)


def read_id_map(path: Path) -> dict[str, str]:
    """Return pseudonym -> employee number from id_map.csv.

    The pseudonym column is found by its values (P-001 ...), so the header may be
    Korean or English. Raises InputRejected when the file is missing or malformed.
    """
    if not path.is_file():
        raise InputRejected(
            f"가명 대응표가 없습니다: {path}. 같은 분석 실행의 private/id_map.csv를 --id-map으로 주세요."
        )
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = [r for r in csv.reader(handle) if any(cell.strip() for cell in r)]
    if rows and not any(_PSEUDONYM.fullmatch(cell.strip()) for cell in rows[0]):
        rows = rows[1:]  # header row
    if not rows or any(len(r) < 2 for r in rows):
        raise InputRejected("가명 대응표의 형식이 다릅니다. 열은 가명ID, 사번 두 개여야 합니다.")
    pid_col = 0 if all(_PSEUDONYM.fullmatch(r[0].strip()) for r in rows) else 1
    if not all(_PSEUDONYM.fullmatch(r[pid_col].strip()) for r in rows):
        raise InputRejected("가명 대응표에서 가명ID 열을 찾지 못했습니다.")
    mapping = {r[pid_col].strip(): r[1 - pid_col].strip() for r in rows}
    if len(mapping) != len(rows) or len(set(mapping.values())) != len(rows):
        raise InputRejected("가명 대응표에 같은 가명ID나 같은 사번이 두 번 이상 있습니다.")
    return mapping


def read_hr_workbook(path: Path) -> HrWorkbook:
    """Read the five HR sheets the indicators need. Raises InputRejected on a missing sheet or column."""
    sheets = _workbook(path, set(HR_COLUMNS))
    missing = [s for s in HR_COLUMNS if s not in sheets]
    if missing:
        raise InputRejected(f"원본 인사 엑셀에 시트가 없습니다: {', '.join(missing)}")
    records = {s: _records(sheets[s], s, cols, "원본 인사 엑셀") for s, cols in HR_COLUMNS.items()}
    return HrWorkbook(
        path=path,
        employees=records["v_employees_current"],
        attendance=records["v_attendance_monthly"],
        reviews=records["hr_performance_reviews"],
        compensation=records["hr_compensation_history"],
        training=records["hr_training_enrollments"],
    )
