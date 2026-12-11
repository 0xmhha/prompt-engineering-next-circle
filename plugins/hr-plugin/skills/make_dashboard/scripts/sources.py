"""Read the analyze-hr-attrition-risk result workbook and, optionally, names for the named dashboard.

Every number on the dashboard comes from the result workbook, which analyze-hr-attrition-risk
wrote with pseudonyms only. The original HR workbook is read for two columns,
employee_id and name, and only when the user gives it.
"""

import csv
import re
from datetime import date, timedelta
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from errors import InputRejected
from xlsx_read import Grid, WorkbookError, read_grids

__all__ = [
    "Identity",
    "Identifiers",
    "ResultData",
    "default_id_map",
    "check_same_reference",
    "load_identifiers",
    "load_identity",
    "load_result",
]

# Sheet names written by analyze-hr-attrition-risk; they are its contract with this skill.
EMPLOYEE_SHEET: Final = "직원별 위험도"
TEAM_SHEET: Final = "조직별 위험도"
BACKTEST_SHEET: Final = "백테스트"
QUALITY_SHEET: Final = "데이터 품질"
RULES_SHEET: Final = "점수 규칙"
INFO_SHEET: Final = "분석 정보"
INDICATOR_SHEET: Final = "직원별 지표"
TEAM_METRIC_SHEET: Final = "조직 지표"
TREND_SHEET: Final = "월별 초과근무"
REQUIRED_SHEETS: Final = (EMPLOYEE_SHEET, TEAM_SHEET)

EMPLOYEES_SOURCE_SHEET: Final = "v_employees_current"
ID_COLUMN: Final = "employee_id"
NAME_COLUMN: Final = "name"
AS_OF_COLUMN: Final = "as_of"
# Excel stores dates as days since this day (the 1900 leap-year bug included).
_EXCEL_EPOCH: Final = date(1899, 12, 30)
_ISO_DATE: Final = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_SERIAL: Final = re.compile(r"\d{5}(?:\.0+)?")
_MONTH_LENGTH: Final = len("YYYY-MM")
ID_MAP_FILE: Final = "id_map.csv"
RESULT_DIR: Final = "result"
PRIVATE_DIR: Final = "private"

GRADES: Final = ("상", "중", "하")
UNCLASSIFIED: Final = "미분류"
COMPANY_ROW: Final = "전사"
COMPANY_MEAN_PREFIX: Final = "전사 평균 "
LIMIT_LABEL: Final = "한계"
FACTOR_OFF_PREFIX: Final = "꺼진 요인: "
NO_BACKTEST_LABEL: Final = "백테스트"
COUNTER_LOW: Final = "하 등급 퇴사자"
COUNTER_STAYED: Final = "상 등급 잔류자"
# The feature each factor reads, so an indicator column can say its factor is off.
FACTOR_FEATURE: Final = {"H-1": "F-3", "H-2": "F-1", "H-3": "F-4", "H-4": "F-5", "H-5": "F-6"}
# Identifiers shorter than these would match ordinary words and numbers.
MIN_EMPLOYEE_NUMBER_LENGTH: Final = 4
MIN_NAME_LENGTH: Final = 2

_FEATURE_HEADER: Final = re.compile(r"(F-\d+) (.+)")
_FACTOR_LABEL: Final = re.compile(r"(H-\d+) (.+)")
# Run folders are <date> or <date>_v<version>, plus -r<N> for a repeated development
# run (analyze-hr-attrition-risk D-22, D-23, D-27).
_RUN_DATE: Final = re.compile(r"(\d{4}-\d{2}-\d{2})(?:_v[0-9.]+)?(-r\d+)?")
# File-name dates, the same formats analyze-hr-attrition-risk reads. Day patterns
# come first and a month pattern cannot match inside a day.
_NAME_DAYS: Final = (
    re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)"),
)
_NAME_MONTHS: Final = (
    re.compile(r"(?<!\d)(\d{4})-(\d{2})(?![\d-])"),
    re.compile(r"(?<!\d)(\d{4})(\d{2})(?!\d)"),
)
_NAME_YEARS: Final = range(2000, 2100)
_LAST_MONTH: Final = 12
_LIST_SEPARATOR: Final = ", "
_REASON_SEPARATOR: Final = "; "

REASON_NO_SHEET: Final = "결과 파일에 '{sheet}' 시트가 없습니다. analyze-hr-attrition-risk를 다시 실행하면 생깁니다."
REASON_NO_LABELS: Final = "퇴사 기록이 없어 점수를 실제 퇴사와 비교하지 못했습니다."


@dataclass(frozen=True, slots=True)
class Identity:
    """Who a pseudonym is, for the named dashboard only."""

    employee_number: str
    name: str | None


@dataclass(frozen=True, slots=True)
class Identifiers:
    """Every employee number and name in the original workbook, for the privacy scan."""

    employee_numbers: frozenset[str]
    names: frozenset[str]


@dataclass(slots=True)
class ResultData:
    """Everything the dashboard shows, read from the result workbook. JSON-ready values only."""

    source_name: str
    reference_date: str | None
    reference_source: str
    employees: list[dict[str, object]]
    teams: list[dict[str, object]]
    info: dict[str, object] = field(default_factory=dict)
    indicators: list[dict[str, object]] = field(default_factory=list)
    metric_names: list[str] = field(default_factory=list)
    company_metrics: list[float | None] = field(default_factory=list)
    trend: dict[str, object] | None = None
    hypotheses: list[dict[str, str]] = field(default_factory=list)
    factors_off: list[dict[str, str]] = field(default_factory=list)
    backtest: dict[str, object] | None = None
    leavers_graded_low: list[str] = field(default_factory=list)
    high_who_stayed: list[str] = field(default_factory=list)
    quality: list[list[str]] = field(default_factory=list)
    limits: list[str] = field(default_factory=list)
    unavailable: dict[str, str] = field(default_factory=dict)
    run_suffix: str = ""


# --- small parsers ---------------------------------------------------------


def _number(text: str | None) -> float | None:
    if text in (None, ""):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _integer(text: str | None) -> int | None:
    value = _number(text)
    return int(value) if value is not None and value.is_integer() else None


def _split(text: str | None, separator: str) -> list[str]:
    return [part.strip() for part in (text or "").split(separator) if part.strip()]


def _cell(row: Sequence[str | None], index: int) -> str | None:
    return row[index] if index < len(row) else None


def _table(grid: Grid) -> tuple[list[str], list[list[str | None]]]:
    """Return the header and the non-blank rows of a plain one-table sheet."""
    if not grid:
        return [], []
    header = [(cell or "").strip() for cell in grid[0]]
    rows = [list(row) for row in grid[1:] if any(cell not in (None, "") for cell in row)]
    return header, rows


def _blocks(grid: Grid) -> list[list[list[str | None]]]:
    """Split a sheet into tables separated by blank rows."""
    blocks: list[list[list[str | None]]] = []
    current: list[list[str | None]] = []
    for row in grid:
        if any(cell not in (None, "") for cell in row):
            current.append(list(row))
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def _column(header: list[str], name: str, sheet: str) -> int:
    if name not in header:
        raise InputRejected(f"Column '{name}' missing in sheet '{sheet}'. Columns present: {', '.join(header)}.")
    return header.index(name)


# --- the result workbook -----------------------------------------------------


def _employees(grid: Grid) -> list[dict[str, object]]:
    header, rows = _table(grid)
    col = {name: _column(header, name, EMPLOYEE_SHEET) for name in ("가명ID", "조직", "본부", "점수", "등급")}
    before = header.index("상한 적용 전 등급") if "상한 적용 전 등급" in header else None
    factors = header.index("요인") if "요인" in header else None
    reasons = header.index("판단 근거") if "판단 근거" in header else None
    employees = []
    for row in rows:
        grade = (_cell(row, col["등급"]) or "").strip()
        score = _integer(_cell(row, col["점수"]))
        if not grade:
            # A blank grade is a person the analysis left ungraded. They still
            # count in the total, shown as unclassified rather than dropped.
            grade = UNCLASSIFIED
        elif grade not in GRADES or score is None:
            raise InputRejected(f"Sheet '{EMPLOYEE_SHEET}' has a row without a valid score or grade.")
        employees.append(
            {
                "pid": _cell(row, col["가명ID"]) or "",
                "team": _cell(row, col["조직"]) or "",
                "division": _cell(row, col["본부"]) or "",
                "score": score,
                "grade": grade,
                "grade_before_cap": _cell(row, before) if before is not None else None,
                "factors": _split(_cell(row, factors), _LIST_SEPARATOR) if factors is not None else [],
                "reasons": _split(_cell(row, reasons), _REASON_SEPARATOR) if reasons is not None else [],
                "values": {},
                "not_judged": {},
            }
        )
    return employees


def _teams(grid: Grid) -> list[dict[str, object]]:
    header, rows = _table(grid)
    col = {name: _column(header, name, TEAM_SHEET) for name in ("조직", "본부", "인원", *GRADES, "등급")}
    main = header.index("주요 요인") if "주요 요인" in header else None
    merged = header.index("합산된 팀") if "합산된 팀" in header else None
    return [
        {
            "name": _cell(row, col["조직"]) or "",
            "division": _cell(row, col["본부"]) or "",
            "size": _integer(_cell(row, col["인원"])) or 0,
            "counts": {g: _integer(_cell(row, col[g])) or 0 for g in GRADES},
            "grade": _cell(row, col["등급"]) or "",
            "main_factors": _split(_cell(row, main), _LIST_SEPARATOR) if main is not None else [],
            "merged_from": _split(_cell(row, merged), _LIST_SEPARATOR) if merged is not None else [],
            "metrics": [],
        }
        for row in rows
    ]


def _apply_info(data: ResultData, grid: Grid) -> None:
    _, rows = _table(grid)
    means: dict[str, float | None] = {}
    for row in rows:
        key, value = _cell(row, 0) or "", _cell(row, 1)
        if key == LIMIT_LABEL and value:
            data.limits.append(value)
        elif key.startswith(COMPANY_MEAN_PREFIX):
            feature = _FEATURE_HEADER.match(key[len(COMPANY_MEAN_PREFIX) :])
            if feature:
                means[feature.group(1)] = _number(value)
        else:
            data.info[key] = value
    for indicator in data.indicators:
        indicator["company"] = means.get(str(indicator["id"]))
    if data.info.get("기준일"):
        data.reference_date = str(data.info["기준일"])
        data.reference_source = "분석 정보"


def _apply_indicators(data: ResultData, grid: Grid) -> None:
    header, rows = _table(grid)
    pid_col = _column(header, "가명ID", INDICATOR_SHEET)
    columns = [(i, m.group(1), m.group(2)) for i, h in enumerate(header) if (m := _FEATURE_HEADER.fullmatch(h))]
    missing_col = header.index("판정 못 한 지표") if "판정 못 한 지표" in header else None
    data.indicators = [{"id": fid, "name": name, "company": None} for _, fid, name in columns]
    by_pid = {str(e["pid"]): e for e in data.employees}
    for row in rows:
        employee = by_pid.get(_cell(row, pid_col) or "")
        if employee is None:
            continue
        employee["values"] = {fid: _number(_cell(row, i)) for i, fid, _ in columns}
        reasons: dict[str, str] = {}
        for item in _split(_cell(row, missing_col) if missing_col is not None else None, _REASON_SEPARATOR):
            fid, _, reason = item.partition(": ")
            reasons[fid] = reason
        employee["not_judged"] = reasons


def _apply_team_metrics(data: ResultData, grid: Grid) -> None:
    header, rows = _table(grid)
    data.metric_names = header[3:]
    by_key = {(str(t["name"]), str(t["division"])): t for t in data.teams}
    for row in rows:
        values = [_number(_cell(row, i)) for i in range(3, len(header))]
        if _cell(row, 0) == COMPANY_ROW:
            data.company_metrics = values
            continue
        team = by_key.get((_cell(row, 0) or "", _cell(row, 1) or ""))
        if team is not None:
            team["metrics"] = values


def _apply_trend(data: ResultData, grid: Grid) -> None:
    _, rows = _table(grid)
    meta: dict[str, tuple[str, str]] = {}
    points: dict[str, dict[str, dict[str, object]]] = {}
    for row in rows:
        unit, division, month = _cell(row, 0) or "", _cell(row, 1) or "", _cell(row, 2) or ""
        key = COMPANY_ROW if unit == COMPANY_ROW else f"{unit}|{division}"
        meta.setdefault(key, (unit, division))
        points.setdefault(key, {})[month] = {"people": _integer(_cell(row, 3)) or 0, "mean": _number(_cell(row, 4))}
    months = sorted({month for series in points.values() for month in series})
    data.trend = {
        "months": months,
        "series": {
            key: {"team": meta[key][0], "division": meta[key][1], "points": [points[key].get(m) for m in months]}
            for key in points
        },
    }


def _apply_backtest(data: ResultData, grid: Grid) -> None:
    blocks = _blocks(grid)
    if not blocks or len(blocks[0]) < 2 or _cell(blocks[0][1], 0) == NO_BACKTEST_LABEL:
        data.unavailable["backtest"] = REASON_NO_LABELS
        return
    summary = [[_cell(r, 0) or "", _cell(r, 1) or ""] for r in blocks[0][1:]]
    tables = {(_cell(block[0], 0) or ""): block for block in blocks[1:]}
    grades = [[c or "" for c in row[:4]] for row in tables.get("등급", [[]])[1:]]
    factors = [[c or "" for c in row[:7]] for row in tables.get("요인", [[]])[1:]]
    counter: dict[str, list[str]] = {}
    for row in tables.get("반례", [[]])[1:]:
        counter[_cell(row, 0) or ""] = _split(_cell(row, 1), _LIST_SEPARATOR)
    data.backtest = {"summary": summary, "grades": grades, "factors": factors}
    data.leavers_graded_low = counter.get(COUNTER_LOW, [])
    data.high_who_stayed = counter.get(COUNTER_STAYED, [])


def _apply_quality(data: ResultData, grid: Grid) -> None:
    _, rows = _table(grid)
    for row in rows:
        key, value = _cell(row, 0) or "", _cell(row, 1) or ""
        if key.startswith(FACTOR_OFF_PREFIX):
            label = key[len(FACTOR_OFF_PREFIX) :]
            factor = _FACTOR_LABEL.match(label)
            data.factors_off.append(
                {
                    "id": factor.group(1) if factor else "",
                    "name": factor.group(2) if factor else label,
                    "reason": value,
                    "feature": FACTOR_FEATURE.get(factor.group(1), "") if factor else "",
                }
            )
        data.quality.append([key, value])


def _apply_rules(data: ResultData, grid: Grid) -> None:
    _, rows = _table(grid)
    for row in rows:
        factor = _FACTOR_LABEL.fullmatch(_cell(row, 0) or "")
        if factor:
            data.hypotheses.append({"id": factor.group(1), "name": factor.group(2), "rule": _cell(row, 1) or ""})
        elif _cell(row, 0) == "규칙 버전":
            data.info["규칙 버전"] = _cell(row, 1)


def dates_in_name(stem: str) -> set[str]:
    """Return the dates in a file name: YYYY-MM-DD or YYYYMMDD as a day, YYYY-MM or YYYYMM as a month.

    Days come back as YYYY-MM-DD and months as YYYY-MM. Digit runs that are not
    a real date are ignored.
    """
    found: set[str] = set()
    for pattern in _NAME_DAYS:
        for year, month, day in pattern.findall(stem):
            if int(year) not in _NAME_YEARS:
                continue
            try:
                found.add(date(int(year), int(month), int(day)).isoformat())
            except ValueError:
                continue
    for pattern in _NAME_MONTHS:
        for year, month in pattern.findall(stem):
            if int(year) in _NAME_YEARS and 1 <= int(month) <= _LAST_MONTH:
                found.add(f"{year}-{month}")
    return found


def _date_from_name(stem: str) -> tuple[str | None, str]:
    found = dates_in_name(stem)
    if len(found) > 1:
        return None, f"파일 이름에 날짜가 {len(found)}개 있음"
    if found:
        value = found.pop()
        return value, "파일 이름의 날짜" if len(value) > _MONTH_LENGTH else "파일 이름의 연월"
    return None, ""


def _reference_from_path(path: Path) -> tuple[str | None, str]:
    for part in reversed(path.resolve().parts[:-1]):
        run = _RUN_DATE.fullmatch(part)
        if run:
            return run.group(1), "실행 폴더 이름"
    return _date_from_name(path.stem)


def run_suffix_from_path(path: Path) -> str:
    """Return the -r<N> of the run folder that holds the workbook, or "" (analyze-hr-attrition-risk D-27)."""
    for part in reversed(path.resolve().parts[:-1]):
        run = _RUN_DATE.fullmatch(part)
        if run:
            return run.group(2) or ""
    return ""


_OPTIONAL: Final = (
    (INDICATOR_SHEET, _apply_indicators, ("indicators",)),
    (INFO_SHEET, _apply_info, ("info", "limits")),
    (TEAM_METRIC_SHEET, _apply_team_metrics, ("heatmap",)),
    (TREND_SHEET, _apply_trend, ("trend",)),
    (BACKTEST_SHEET, _apply_backtest, ("backtest",)),
    (QUALITY_SHEET, _apply_quality, ("quality",)),
    (RULES_SHEET, _apply_rules, ("hypotheses",)),
)


def load_result(path: Path) -> ResultData:
    """Read the analyze-hr-attrition-risk result workbook. Sheets other than the two required ones are optional.

    A missing optional sheet is recorded in unavailable with the reason the
    dashboard shows in its place.

    Raises:
        InputRejected: the file is unreadable or a required sheet or column is missing.
    """
    try:
        grids = read_grids(path)
    except WorkbookError as err:
        raise InputRejected(str(err)) from err
    for sheet in REQUIRED_SHEETS:
        if sheet not in grids:
            raise InputRejected(
                f"Sheet '{sheet}' not found; this is not an analyze-hr-attrition-risk result workbook. "
                f"Sheets in the workbook: {', '.join(grids)}."
            )
    reference, source = _reference_from_path(path)
    data = ResultData(
        source_name=path.name,
        reference_date=reference,
        reference_source=source,
        employees=_employees(grids[EMPLOYEE_SHEET]),
        teams=_teams(grids[TEAM_SHEET]),
        run_suffix=run_suffix_from_path(path),
    )
    for sheet, apply, sections in _OPTIONAL:
        if sheet in grids:
            apply(data, grids[sheet])
        else:
            for section in sections:
                data.unavailable.setdefault(section, REASON_NO_SHEET.format(sheet=sheet))
    return data


# --- identities (named dashboard only) ---------------------------------------


def default_id_map(result_path: Path) -> Path | None:
    """Return <run folder>/private/id_map.csv when the workbook sits in a run's result/ folder."""
    folder = result_path.resolve().parent
    if folder.name != RESULT_DIR:
        return None
    candidate = folder.parent / PRIVATE_DIR / ID_MAP_FILE
    return candidate if candidate.is_file() else None


def _read_id_map(path: Path) -> dict[str, str]:
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except OSError as err:
        raise InputRejected(f"Pseudonym map '{path.name}' could not be read ({type(err).__name__}).") from err
    if not rows or not {"pseudonym", ID_COLUMN} <= set(rows[0]):
        raise InputRejected(f"Pseudonym map '{path.name}' needs the columns pseudonym and {ID_COLUMN}.")
    return {row["pseudonym"]: row[ID_COLUMN] for row in rows}


def _read_people(workbook: Path) -> tuple[dict[str, str | None], bool]:
    try:
        grids = read_grids(workbook, only={EMPLOYEES_SOURCE_SHEET})
    except WorkbookError as err:
        raise InputRejected(str(err)) from err
    if EMPLOYEES_SOURCE_SHEET not in grids:
        raise InputRejected(f"Sheet '{EMPLOYEES_SOURCE_SHEET}' not found in the HR workbook.")
    header, rows = _table(grids[EMPLOYEES_SOURCE_SHEET])
    id_col = _column(header, ID_COLUMN, EMPLOYEES_SOURCE_SHEET)
    name_col = header.index(NAME_COLUMN) if NAME_COLUMN in header else None
    people = {
        (_cell(row, id_col) or "").strip(): (_cell(row, name_col) if name_col is not None else None)
        for row in rows
        if (_cell(row, id_col) or "").strip()
    }
    return people, name_col is not None


def _as_iso(value: str) -> str | None:
    text = value.strip()
    if _ISO_DATE.match(text):
        return text[:10]
    if _SERIAL.fullmatch(text):
        return (_EXCEL_EPOCH + timedelta(days=int(float(text)))).isoformat()
    return None


def _workbook_reference(workbook: Path) -> tuple[str | None, str]:
    """Return the HR workbook's reference date and where it came from: as_of, then the file name."""
    try:
        grids = read_grids(workbook, only={EMPLOYEES_SOURCE_SHEET})
    except WorkbookError as err:
        raise InputRejected(str(err)) from err
    grid = grids.get(EMPLOYEES_SOURCE_SHEET)
    if grid:
        header, rows = _table(grid)
        if AS_OF_COLUMN in header:
            col = header.index(AS_OF_COLUMN)
            dates = {d for row in rows if (d := _as_iso(_cell(row, col) or ""))}
            if len(dates) > 1:
                return None, f"{AS_OF_COLUMN} 값이 {len(dates)}개로 섞여 있음"
            if dates:
                return dates.pop(), AS_OF_COLUMN
    value, source = _date_from_name(workbook.stem)
    return value, source or "기준일 정보 없음"


def check_same_reference(result_reference: str | None, workbook: Path) -> None:
    """Refuse an HR workbook whose reference date differs from the result's.

    Full dates are compared when both sides have one; otherwise the months are.
    When either side has no date, the two cannot be matched, which is refused
    too: names joined from another month would mislabel people.

    Raises:
        InputRejected: the dates differ or cannot be compared.
    """
    hr_reference, source = _workbook_reference(workbook)
    if result_reference is None or hr_reference is None:
        raise InputRejected(
            "기준일 불일치를 확인할 수 없어 대시보드를 만들지 않았습니다. "
            f"결과 엑셀: {result_reference or '기준일 정보 없음'}, 원본 인사데이터: {hr_reference or source}. "
            "같은 기준일의 두 파일인지 확인한 뒤 다시 실행하세요."
        )
    full = len(result_reference) > _MONTH_LENGTH and len(hr_reference) > _MONTH_LENGTH
    same = result_reference == hr_reference if full else result_reference[:_MONTH_LENGTH] == hr_reference[:_MONTH_LENGTH]
    if not same:
        raise InputRejected(
            "기준일 불일치: 대시보드를 만들지 않았습니다. "
            f"결과 엑셀 기준일 {result_reference}, 원본 인사데이터 기준일 {hr_reference} ({source}). "
            "같은 달의 결과 엑셀과 원본 인사데이터로 다시 실행하세요."
        )


def load_identity(
    workbook: Path, id_map: Path, pseudonyms: Sequence[str]
) -> tuple[dict[str, Identity], Identifiers, bool]:
    """Join the pseudonym map with employee numbers and names from the HR workbook.

    Returns the identity of every pseudonym, every identifier in the workbook
    (for the privacy scan), and whether the workbook has a name column.

    Raises:
        InputRejected: the map does not belong to this result (its pseudonyms
            differ), or the workbook lacks the employees sheet or employee_id.
    """
    mapping = _read_id_map(id_map)
    if set(mapping) != set(pseudonyms):
        raise InputRejected(
            "The pseudonym map does not match this result workbook (different run). "
            "Use the id_map.csv from the same run folder."
        )
    people, has_names = _read_people(workbook)
    identities = {pid: Identity(number, people.get(number)) for pid, number in mapping.items()}
    numbers = {n for n in (*people, *mapping.values()) if len(n) >= MIN_EMPLOYEE_NUMBER_LENGTH}
    names = {name.strip() for name in people.values() if name and len(name.strip()) >= MIN_NAME_LENGTH}
    return identities, Identifiers(frozenset(numbers), frozenset(names)), has_names


def load_identifiers(workbook: Path) -> Identifiers:
    """Read every employee number and name in the HR workbook, for the privacy scan only.

    Raises:
        InputRejected: the workbook lacks the employees sheet or employee_id.
    """
    people, _ = _read_people(workbook)
    numbers = {n for n in people if len(n) >= MIN_EMPLOYEE_NUMBER_LENGTH}
    names = {name.strip() for name in people.values() if name and len(name.strip()) >= MIN_NAME_LENGTH}
    return Identifiers(frozenset(numbers), frozenset(names))
