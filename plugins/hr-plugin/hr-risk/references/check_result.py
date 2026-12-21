"""Check an hr-risk result workbook against its pseudonymized input.

Usage:
    python3 -IB check_result.py --result <결과.xlsx> --input <가명 파일.xlsx>
        [--analyst <01_analyst.json>] [--as-of YYYY-MM-DD]
        [--source <원본.xlsx> [--scan <폴더> ...]] [--private <대응표 폴더>]

Without --source, only files without personal data are read: the result, the
pseudonymized input and 01_analyst.json. With --source, the source workbook is read
in memory and every file under the scanned folders (default: the result's folder)
is searched for a source employee ID or name. A scanned folder with no readable
file (.html .json .md .csv .txt .xlsx) fails the check.

Cell values are never printed, only sheet, column and file names and counts.
Standard library only. Exit codes: 0 통과, 1 실패.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

# `python3 -I` leaves this folder off sys.path; the reader lives beside this file.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_input as ci  # noqa: E402
from mask_input import ID_COLUMN, NAME_HEADERS, employee_id  # noqa: E402

SHEET_RISK = "직원별_위험"
SHEET_MEMO = "분석메모"
RESULT_SHEETS = (SHEET_RISK, "직원별_지표", "조직별_위험", "조직별_지표", "지표_정의", SHEET_MEMO)
SEQ_COLUMN, GRADE_COLUMN = "순번ID", "등급"
GRADE_KEYS = {"상": "high", "중": "mid", "하": "low", "판단 불가": "unclassified"}
MEMO_STEP, MEMO_TEXT, MEMO_CHECK_STEP = "단계", "내용", "4."
AS_OF_RE = re.compile(r"기준일 (\d{4}-\d{2}-\d{2})")
CUT_RE = re.compile(r"^`([^`]+)`: .*의 기록 (\d+)건은 쓰지 않는다$")
MAPPING_GLOB = "대응표_*.csv"
KEY_FILE = "pseudonym.key"
TEXT_SUFFIXES = frozenset({".html", ".json", ".md", ".csv", ".txt"})
PASS, FAIL = "통과", "실패"
EXIT_CODES = {PASS: 0, FAIL: 1}


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str


def load(path: Path, sheets: Iterable[str]) -> dict[str, tuple[list[str], list[dict]]]:
    return ci.read_workbook(path, set(sheets))[1]


def check_sheets(result: dict) -> Check:
    missing = [s for s in RESULT_SHEETS if s not in result]
    return Check("결과 시트", not missing, "6개" if not missing else f"없는 시트 {', '.join(missing)}")


def check_people(result: dict, roster: list[dict]) -> Check:
    want = {str(r[ID_COLUMN]) for r in roster if r.get(ID_COLUMN) is not None}
    got = [str(r.get(SEQ_COLUMN)) for r in result.get(SHEET_RISK, ([], []))[1]]
    dup = sum(n - 1 for n in Counter(got).values() if n > 1)
    missing, extra = len(want - set(got)), len(set(got) - want)
    ok = not (dup or missing or extra)
    return Check("직원", ok, f"{len(want)}명" if ok else f"빠진 {missing}명, 입력에 없는 {extra}명, 중복 {dup}행")


def grade_counts(result: dict) -> dict[str, int]:
    counts = Counter(str(r.get(GRADE_COLUMN)) for r in result.get(SHEET_RISK, ([], []))[1])
    return {key: counts.get(grade, 0) for grade, key in GRADE_KEYS.items()} | {"total": sum(counts.values())}


def check_grades(result: dict, analyst: dict | None, headcount: int) -> Check:
    counts = grade_counts(result)
    wrong = [k for k in counts if analyst is not None and analyst.get(k) != counts[k]]
    if counts["total"] != headcount:
        wrong.append("입력 직원 수")
    detail = ", ".join(f"{k} {v}" for k, v in counts.items())
    return Check("등급 수", not wrong, detail if not wrong else f"{detail}. 다른 값: {', '.join(wrong)}")


def memo_rows(result: dict) -> list[dict]:
    return result.get(SHEET_MEMO, ([], []))[1]


def check_as_of(result: dict, analyst: dict | None, as_of: str | None) -> Check:
    rows = memo_rows(result)
    found = AS_OF_RE.match(str(rows[0].get(MEMO_TEXT, ""))) if rows else None
    memo = found.group(1) if found else None
    seen = {"입력": as_of, "분석메모": memo} | ({"01_analyst.json": analyst.get("as_of")} if analyst is not None else {})
    ok = as_of is not None and len(set(seen.values())) == 1
    return Check("기준일", ok, str(as_of) if ok else ", ".join(f"{k} {v or '없음'}" for k, v in seen.items()))


def check_cut(result: dict, report: ci.Report) -> Check:
    """Each 'records after the base date' count from the input check must appear in 분석메모 4."""
    expected = [(m.group(1), m.group(2)) for item in report.items["참고"] if (m := CUT_RE.match(item))]
    text = " ".join(str(r.get(MEMO_TEXT, "")) for r in memo_rows(result) if str(r.get(MEMO_STEP, "")).startswith(MEMO_CHECK_STEP))
    missing = [sheet for sheet, n in expected if not re.search(rf"(?<!\d){n}(?!\d)", text)]
    ok = not missing
    return Check("기준일 뒤 기록", ok, f"{len(expected)}개 시트" if ok else f"분석메모에 건수가 없는 시트 {', '.join(missing)}")


def source_identifiers(source: Path) -> tuple[set[str], set[str]]:
    names_all, _ = ci.read_workbook(source, set())
    _, book = ci.read_workbook(source, set(names_all))
    ids: set[str] = set()
    names: set[str] = set()
    for headers, records in book.values():
        for header in headers:
            if header == ID_COLUMN:
                ids.update(employee_id(r[header]) for r in records if r.get(header) is not None)
            elif header.strip().lower() in NAME_HEADERS:
                names.update(str(r[header]).strip() for r in records if isinstance(r.get(header), str) and r[header].strip())
    return ids, names


def token_pattern(values: Iterable[str], letters: str, end: bool = True) -> re.Pattern[str] | None:
    """Match any value that starts a word, and with end=True also ends one.

    An ID glued to other digits is part of a date or another number. A Korean name
    is often followed by a particle ("님", "의"), so names only need to start a word.
    """
    alternatives = "|".join(re.escape(v) for v in sorted(values, key=len, reverse=True))
    tail = rf"(?![{letters}])" if end else ""
    return re.compile(rf"(?<![{letters}])(?:{alternatives}){tail}") if alternatives else None


def file_text(path: Path) -> str:
    if path.suffix == ".xlsx":
        names, book = ci.read_workbook(path, set())
        _, book = ci.read_workbook(path, set(names))
        return "\n".join(str(v) for _, rows in book.values() for r in rows for k, v in r.items() if k != ci.ROW and v is not None)
    return path.read_text(encoding="utf-8", errors="ignore")


def check_leaks(source: Path, folders: Sequence[Path], skip: Iterable[Path]) -> Check:
    ids, names = source_identifiers(source)
    id_re, name_re = token_pattern(ids, "0-9A-Za-z"), token_pattern(names, "가-힣A-Za-z", end=False)
    skipped = {p.resolve() for p in skip}
    hits: list[str] = []
    scanned = 0
    for folder in folders:
        in_folder = 0
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES | {".xlsx"}:
                continue
            if any(path.resolve() == s or s in path.resolve().parents for s in skipped):
                continue
            in_folder += 1
            scanned += 1
            text = file_text(path)
            n_ids = len(id_re.findall(text)) if id_re else 0
            n_names = len(name_re.findall(text)) if name_re else 0
            if n_ids or n_names:
                hits.append(f"{path.name} 사번 {n_ids}건 이름 {n_names}건")
        # A wrong --scan path, or a folder of other file types, would otherwise pass unread.
        if in_folder == 0:
            hits.append(f"{folder.name} 폴더에서 읽은 파일 0개 (읽는 확장자: {' '.join(sorted(TEXT_SUFFIXES | {'.xlsx'}))})")
    ok = not hits
    return Check("원본 사번과 이름", ok, f"파일 {scanned}개, 0건" if ok else "; ".join(hits))


def check_private(folder: Path) -> Check:
    """The folder holds mappings and the key file; subfolders belong to other runs."""
    others = sorted(p.name for p in folder.iterdir() if p.is_file() and not p.match(MAPPING_GLOB) and p.name != KEY_FILE) if folder.is_dir() else []
    mapped = list(folder.glob(MAPPING_GLOB)) if folder.is_dir() else []
    ok = bool(mapped) and not others
    return Check("대응표 폴더", ok, f"대응표 {len(mapped)}개" + (f", 다른 파일 {', '.join(others)}" if others else ""))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="hr-risk 결과 엑셀을 가명 입력과 대조한다")
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True, help="가명 파일")
    parser.add_argument("--analyst", type=Path, help="01_analyst.json")
    parser.add_argument("--as-of", type=ci.dt.date.fromisoformat, help="입력 검사에 --as-of를 썼을 때 그 날짜")
    parser.add_argument("--source", type=Path, help="원본. 주면 원본 사번과 이름이 남았는지 찾는다")
    parser.add_argument("--scan", type=Path, action="append", help="찾을 폴더. 기본은 결과 엑셀의 폴더")
    parser.add_argument("--private", type=Path, help="대응표 폴더. 대응표만 있는지 본다")
    args = parser.parse_args(argv)
    try:
        spec = json.loads(ci.SPEC_FILE.read_text(encoding="utf-8"))
        result = load(args.result, RESULT_SHEETS)
        report, as_of, headcount = ci.check(args.input, args.as_of, spec)
        roster = load(args.input, {ci.EMPLOYEES}).get(ci.EMPLOYEES, ([], []))[1]
        analyst = json.loads(args.analyst.read_text(encoding="utf-8")) if args.analyst else None
        checks = [
            check_sheets(result),
            check_people(result, roster),
            check_grades(result, analyst, headcount),
            check_as_of(result, analyst, as_of.isoformat() if as_of else None),
            check_cut(result, report),
        ]
        if args.source:
            skip = [args.source, *([args.private] if args.private else [])]
            checks.append(check_leaks(args.source, args.scan or [args.result.parent], skip))
        if args.private:
            checks.append(check_private(args.private))
    except (OSError, KeyError, IndexError, ValueError, ci.zipfile.BadZipFile, ci.ET.ParseError) as err:
        # The exception text can carry a path or a cell value, so only its type is shown.
        sys.stdout.write(f"결과 대조 판정: {FAIL}\n이유: 파일을 읽을 수 없다({type(err).__name__})\n")
        return EXIT_CODES[FAIL]
    verdict = PASS if all(c.ok for c in checks) else FAIL
    lines = [f"결과 대조 판정: {verdict}", *(f"- {c.name}: {PASS if c.ok else FAIL} ({c.detail})" for c in checks)]
    sys.stdout.write("\n".join(lines) + "\n")
    return EXIT_CODES[verdict]


if __name__ == "__main__":
    raise SystemExit(main())
