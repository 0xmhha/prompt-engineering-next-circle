"""Check an HR workbook against 입력규격.json before hr-risk computes anything.

Usage:
    python3 check_input.py <workbook.xlsx> [--as-of YYYY-MM-DD]

Prints a verdict and its reasons. Exit codes: 0 통과, 3 확인 필요, 4 멈춤.

Cell values are never printed, only sheet and column names, counts and Excel
row numbers: a shifted column can put a name or an employee ID in any cell.
Sheets that the spec does not list are not opened; only their names are read.
Standard library only. The workbook is never changed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

SPEC_FILE = Path(__file__).with_name("입력규격.json")
EMPLOYEES, ATTENDANCE = "v_employees_current", "v_attendance_monthly"
PASS, ASK, STOP = "통과", "확인 필요", "멈춤"
EXIT_CODES = {PASS: 0, ASK: 3, STOP: 4}
EXCEL_EPOCH = dt.date(1899, 12, 30)
MAX_ROWS_SHOWN = 5
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
MONTH_RE = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
ROW = "행"  # key under which a record keeps its Excel row number


class CellError:
    """An Excel error such as #N/A. Never equal to an allowed value."""


class Report:
    """Findings by verdict, plus what to apply silently and what to mention."""

    def __init__(self) -> None:
        self.items: dict[str, list[str]] = {STOP: [], ASK: [], "정리": [], "참고": []}

    def add(self, kind: str, text: str) -> None:
        self.items[kind].append(text)

    @property
    def verdict(self) -> str:
        return STOP if self.items[STOP] else ASK if self.items[ASK] else PASS


def column_index(ref: str) -> int:
    index = 0
    for char in re.match(r"[A-Z]+", ref)[0]:  # type: ignore[index]
        index = index * 26 + ord(char) - 64
    return index


def book_parts(book: zipfile.ZipFile) -> tuple[list[str], list[tuple[str, str]]]:
    """Return the shared strings, and each sheet's name with its part path, in workbook order."""
    shared: list[str] = []
    if "xl/sharedStrings.xml" in book.namelist():
        shared = ["".join(t.text or "" for t in si.iter(MAIN + "t")) for si in ET.fromstring(book.read("xl/sharedStrings.xml"))]
    targets = {r.get("Id"): r.get("Target", "").lstrip("/") for r in ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))}
    parts: list[tuple[str, str]] = []
    for sheet in ET.fromstring(book.read("xl/workbook.xml")).iter(MAIN + "sheet"):
        target = targets.get(sheet.get(REL_ID), "")
        parts.append((sheet.get("name", ""), target if target.startswith("xl/") else f"xl/{target}"))
    return shared, parts


def read_workbook(path: Path, wanted: set[str]) -> tuple[list[str], dict[str, tuple[list[str], list[dict]]]]:
    """Return every sheet name, and headers with records for the wanted sheets only."""
    with zipfile.ZipFile(path) as book:
        shared, parts = book_parts(book)
        sheets = {name: read_sheet(ET.fromstring(book.read(part)), shared) for name, part in parts if name in wanted}
    return [name for name, _ in parts], sheets


def read_sheet(root: ET.Element, shared: list[str]) -> tuple[list[str], list[dict]]:
    grid: list[tuple[int, dict[int, object]]] = []
    for number, row in enumerate(root.iter(MAIN + "row"), 1):
        cells: dict[int, object] = {}
        for position, cell in enumerate(row.iter(MAIN + "c"), 1):
            value = cell_value(cell, shared)
            if value is not None:
                cells[column_index(cell.get("r")) if cell.get("r") else position] = value
        if cells:
            grid.append((int(row.get("r", number)), cells))
    if not grid:
        return [], []
    header = {i: str(v).strip() for i, v in grid[0][1].items()}
    return list(header.values()), [{ROW: n, **{h: cells.get(i) for i, h in header.items()}} for n, cells in grid[1:]]


def cell_value(cell: ET.Element, shared: list[str]) -> object:
    kind, node = cell.get("t"), cell.find(MAIN + "v")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in cell.iter(MAIN + "t")) or None
    if node is None or node.text is None:
        return None
    if kind == "e":
        return CellError()
    if kind == "s":
        return shared[int(node.text)] or None
    if kind in ("str", "b"):
        return node.text
    return float(node.text)


def parse(value: object, kind: str) -> object:
    """Turn a cell into the spec's type; raise ValueError when it cannot be read."""
    if isinstance(value, CellError):
        raise ValueError
    if kind == "글자":
        return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
    if kind == "숫자":
        return float(value)  # type: ignore[arg-type]
    if kind == "날짜":
        return EXCEL_EPOCH + dt.timedelta(days=int(value)) if isinstance(value, float) else dt.date.fromisoformat(str(value)[:10])
    if isinstance(value, float):  # 년월 kept as an Excel date
        return (EXCEL_EPOCH + dt.timedelta(days=int(value))).replace(day=1)
    match = MONTH_RE.fullmatch(str(value))
    if not match:
        raise ValueError
    return dt.date(int(match[1]), int(match[2]), 1)


def rows_text(rows: list[int]) -> str:
    shown = ", ".join(str(r) for r in sorted(rows)[:MAX_ROWS_SHOWN])
    return f"{len(rows)}건(엑셀 {shown}행{' 등' if len(rows) > MAX_ROWS_SHOWN else ''})"


def trim(records: list[dict]) -> int:
    """Strip blanks around text in place; return how many cells changed."""
    changed = 0
    for record in records:
        for column, value in record.items():
            if isinstance(value, str) and value != value.strip():
                record[column] = value.strip() or None
                changed += 1
    return changed


def unique_records(records: list[dict]) -> list[dict]:
    """Keep the first of records that are identical in every column."""
    seen: dict[tuple, dict] = {}
    for record in records:
        seen.setdefault(tuple((k, str(v)) for k, v in record.items() if k != ROW), record)
    return list(seen.values())


def find_as_of(records: list[dict], given: dt.date | None, report: Report) -> dt.date | None:
    """Return the base date. A single as_of wins; otherwise the date the user gave."""
    dates: set[object] = set()
    for record in records:
        try:
            dates.add(parse(record["as_of"], "날짜") if record.get("as_of") is not None else None)
        except (ValueError, OverflowError):
            dates.add(None)
    if len(dates) == 1 and None not in dates:
        found = dates.pop()
        if given and given != found:
            report.add(ASK, f"기준일: `as_of`는 {found}인데 받은 날짜는 {given}이다. 어느 쪽이 맞는지 묻는다")
        return found  # type: ignore[return-value]
    if given:
        report.add("참고", f"`as_of`가 비었거나 여러 값이라 사용자가 알려 준 {given}을 썼다")
        return given
    report.add(ASK, "기준일: `as_of`가 비었거나 읽을 수 없거나 여러 값이다. SKILL.md의 '기준일' 문장으로 묻고, 답을 받으면 --as-of로 다시 검사한다")
    return None


def check_columns(sheet: str, spec: dict, headers: list[str], report: Report) -> tuple[list[str], set[str]]:
    """Report missing and new columns; return the usable columns and the outputs lost."""
    known = [*spec["열"], *spec.get("안 쓰는 열", [])]
    new = [h for h in headers if h not in known]
    if new:
        report.add("참고", f"`{sheet}`: 규격에 없는 열 {', '.join(f'`{h}`' for h in new)}. 점수에 쓰지 않는다")
    doubled = sorted({h for h in headers if h in spec["열"] and headers.count(h) > 1})
    if doubled:
        report.add(STOP, f"`{sheet}`: 같은 이름의 열이 둘 이상이다: {', '.join(doubled)}")
    missing = [c for c in spec["열"] if c not in headers and not (c == "as_of" and sheet == EMPLOYEES)]
    lost: set[str] = set()
    for column in missing:
        axes = spec["열"][column].get("축", spec.get("축", []))
        if spec.get("필수"):
            report.add(STOP, f"`{sheet}`: 필요한 열 `{column}`이 없다")
        else:
            lost.update(axes)
            report.add(ASK, f"`{sheet}`: 열 `{column}`이 없다. 모든 직원의 {', '.join(axes)}을(를) 판단 불가로 둔다" + (". `참고`의 새 열이 이름만 바뀐 것인지 확인한다" if new else ""))
    return [c for c in spec["열"] if c in headers], lost


def check_values(sheet: str, spec: dict, columns: list[str], records: list[dict], report: Report) -> None:
    """Check blanks, types, allowed values and ranges column by column."""
    for column in columns:
        if column == "as_of":
            continue
        rule = spec["열"][column]
        blank: list[dict] = []
        bad: dict[str, list[int]] = defaultdict(list)
        for record in records:
            value = record.get(column)
            if value is None:
                blank.append(record)
                continue
            try:
                parsed = parse(value, rule["형식"])
            except (ValueError, OverflowError):
                bad["형식"].append(record[ROW])
                continue
            if "값" in rule and parsed not in rule["값"]:
                bad["값"].append(record[ROW])
            elif isinstance(parsed, float) and not rule.get("최소", parsed) <= parsed <= rule.get("최대", parsed):
                bad["범위"].append(record[ROW])
        where = f"`{sheet}`의 `{column}`"
        if blank:
            count = rows_text([r[ROW] for r in blank])
            if rule.get("빈칸") == "판단 불가":
                people = len({str(r.get("employee_id")) for r in blank})
                report.add(ASK, f"{where}: 빈칸 {count}. 그 직원 {people}명의 {', '.join(rule['축'])}을(를) 판단 불가로 둔다")
            else:
                report.add(STOP, f"{where}: 빈칸 {count}")
        if bad["형식"]:
            report.add(STOP, f"{where}: {rule['형식']}(으)로 읽을 수 없는 값 {rows_text(bad['형식'])}")
        if bad["값"]:
            report.add(STOP, f"{where}: 허용 값({', '.join(rule['값'])})이 아닌 값 {rows_text(bad['값'])}")
        if bad["범위"]:
            report.add(ASK, f"{where}: {rule.get('최소', '제한 없음')}~{rule.get('최대', '제한 없음')} 밖의 값 {rows_text(bad['범위'])}. 맞는 값인지 묻는다")
        if rule.get("비슷한 이름"):
            check_similar_names(where, records, column, report)


def check_similar_names(where: str, records: list[dict], column: str, report: Report) -> None:
    """Catch names that differ only in inner spaces or letter case."""
    groups: dict[str, set[str]] = defaultdict(set)
    for record in records:
        if isinstance(record.get(column), str):
            groups[re.sub(r"\s", "", record[column]).lower()].add(record[column])
    rows = [r[ROW] for r in records if isinstance(r.get(column), str) and len(groups[re.sub(r"\s", "", r[column]).lower()]) > 1]
    if rows:
        report.add(STOP, f"{where}: 띄어쓰기나 대소문자만 다른 이름이 섞여 있다. 관련 행 {rows_text(rows)}")


def check_keys(sheet: str, spec: dict, records: list[dict], report: Report) -> None:
    keys = spec["키"]
    groups: dict[tuple, list[int]] = defaultdict(list)
    for record in records:
        values = tuple(str(record.get(k)) for k in keys)
        if all(record.get(k) is not None for k in keys):
            groups[values].append(record[ROW])
    clash = [row for rows in groups.values() if len(rows) > 1 for row in rows]
    if clash:
        report.add(STOP, f"`{sheet}`: {' + '.join(keys)}가 같은데 내용이 다른 기록 {rows_text(clash)}")


def last_pay_month(as_of: dt.date) -> dt.date:
    """Return the last pay month that ends on or before the base date, as its first day."""
    first = as_of.replace(day=1)
    month_ends = (as_of + dt.timedelta(days=1)).day == 1
    return first if month_ends else (first - dt.timedelta(days=1)).replace(day=1)


def up_to(records: list[dict], rule_kind: str, column: str, as_of: dt.date) -> list[dict]:
    """Keep records up to the base date, and those whose date cannot be read."""
    limit = last_pay_month(as_of) if rule_kind == "년월" else as_of
    kept = []
    for record in records:
        try:
            if record.get(column) is not None and parse(record[column], rule_kind) > limit:  # type: ignore[operator]
                continue
        except (ValueError, OverflowError):
            pass
        kept.append(record)
    return kept


def check_relations(sheets: dict[str, list[dict]], as_of: dt.date, report: Report) -> None:
    """Checks that compare two columns or a sheet with the base date."""
    late = []
    for record in sheets[EMPLOYEES]:
        try:
            if record.get("hire_date") is not None and parse(record["hire_date"], "날짜") > as_of:  # type: ignore[operator]
                late.append(record[ROW])
        except (ValueError, OverflowError):
            pass
    if late:
        report.add(STOP, f"`{EMPLOYEES}`의 `hire_date`: 기준일 뒤에 입사한 직원 {rows_text(late)}")
    if ATTENDANCE not in sheets:
        return
    over, months = [], set()
    for record in sheets[ATTENDANCE]:
        try:
            months.add(parse(record.get("pay_month"), "년월"))
            absent, scheduled, attended = (record.get(c) for c in ("absent_days", "scheduled_days", "attended_days"))
            if None not in (absent, scheduled, attended) and float(absent) > float(scheduled) - float(attended):  # type: ignore[arg-type]
                over.append(record[ROW])
        except (TypeError, ValueError, OverflowError):
            pass
    if over:
        report.add(ASK, f"`{ATTENDANCE}`의 `absent_days`: 결근이 근무 예정일에서 출근일을 뺀 날보다 많은 기록 {rows_text(over)}. 맞는 값인지 묻는다")
    last = last_pay_month(as_of)
    if last not in months:
        report.add(ASK, f"`{ATTENDANCE}`: 마지막으로 쓸 급여월({last:%Y-%m})의 근태가 없다. 자료가 빠진 것인지 묻는다")


def check(path: Path, given: dt.date | None, spec: dict) -> tuple[Report, dt.date | None, int]:
    """Run every check and return the report, the base date and the headcount."""
    report = Report()
    try:
        names, raw = read_workbook(path, set(spec["시트"]))
    except (OSError, KeyError, IndexError, ValueError, zipfile.BadZipFile, ET.ParseError) as err:
        report.add(STOP, f"엑셀을 읽을 수 없다({type(err).__name__})")
        return report, None, 0
    new = [n for n in names if n not in spec["시트"] and n not in spec["열지 않는 시트"]]
    if new:
        report.add("참고", f"규격에 없는 새 시트 {', '.join(f'`{n}`' for n in new)}. 열지 않았고 점수에 쓰지 않는다")
    if not raw.get(EMPLOYEES, ([], []))[1]:
        report.add(STOP, f"`{EMPLOYEES}` 시트가 없거나 비어 있어 대상과 기준일을 정할 수 없다")
        return report, None, 0

    records: dict[str, list[dict]] = {}
    for sheet, (_, rows) in raw.items():
        trimmed = trim(rows)
        records[sheet] = unique_records(rows)
        if trimmed:
            report.add("정리", f"`{sheet}`: 글자 앞뒤의 빈칸 {trimmed}칸. 계산할 때 지운다")
        if len(rows) > len(records[sheet]):
            report.add("정리", f"`{sheet}`: 모든 열이 같은 중복 {len(rows) - len(records[sheet])}행. 계산할 때 하나만 쓴다")

    as_of = find_as_of(records[EMPLOYEES], given, report)
    lost: set[str] = set()
    for sheet, rule in spec["시트"].items():
        if not records.get(sheet):
            lost.update(rule["축"])
            report.add(ASK, f"`{sheet}` 시트가 없거나 비어 있다. 모든 직원의 {', '.join(rule['축'])}을(를) 판단 불가로 둔다")
            records.pop(sheet, None)
            continue
        columns, gone = check_columns(sheet, rule, raw[sheet][0], report)
        lost |= gone
        date_column = rule.get("날짜 열")
        if as_of and date_column in columns:
            before = len(records[sheet])
            records[sheet] = up_to(records[sheet], rule["열"][date_column]["형식"], date_column, as_of)
            if before > len(records[sheet]):
                after = f"{last_pay_month(as_of):%Y-%m} 급여월 뒤" if rule["열"][date_column]["형식"] == "년월" else "기준일 뒤"
                report.add("참고", f"`{sheet}`: {after}의 기록 {before - len(records[sheet])}건은 쓰지 않는다")
        check_values(sheet, rule, columns, records[sheet], report)
        if all(k in columns for k in rule["키"]):
            check_keys(sheet, rule, records[sheet], report)
    if as_of:
        check_relations(records, as_of, report)

    left = [a for a in spec["점수 축"] if a not in lost]
    if len(left) < spec["최소 축 수"]:
        report.add(STOP, f"구할 수 있는 축이 {len(left)}개뿐이라 종합 점수를 낼 수 없다(최소 {spec['최소 축 수']}개)")
    staff = {str(r.get("employee_id")) for r in records[EMPLOYEES]}
    for sheet, rows in records.items():
        others = len({str(r["employee_id"]) for r in rows if r.get("employee_id") is not None} - staff)
        if others:
            report.add("참고", f"`{sheet}`: 재직자 명단에 없는 사람 {others}명의 기록은 쓰지 않는다")
    return report, as_of, len(records[EMPLOYEES])


def main() -> int:
    parser = argparse.ArgumentParser(description="hr-risk 입력 엑셀이 규격에 맞는지 검사한다")
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--as-of", type=dt.date.fromisoformat, help="as_of로 기준일을 정할 수 없을 때 사용자가 알려 준 날짜")
    args = parser.parse_args()
    report, as_of, headcount = check(args.workbook, args.as_of, json.loads(SPEC_FILE.read_text(encoding="utf-8")))
    lines = [f"판정: {report.verdict}", f"기준일: {as_of or '정할 수 없음'}", f"대상: {headcount}명"]
    for kind, items in report.items.items():
        if items:
            lines += ["", f"{kind} ({len(items)})", *(f"- {item}" for item in items)]
    sys.stdout.write("\n".join(lines) + "\n")
    return EXIT_CODES[report.verdict]


if __name__ == "__main__":
    raise SystemExit(main())
