"""Check hr-risk runs against the reference and against each other.

A run directory is the folder one `claude -p` run executed in. It holds:
- out/hr-plugin/hr-risk/퇴직위험_결과_YYYYMM.xlsx    the result workbook
- out/hr-plugin/hr-risk-private/대응표_YYYYMM.csv  the 순번ID-사번 mapping
- summary.md                                       the run's final chat message

`run` checks one run directory and writes check.json into it.
`set` checks every run directory under a set directory and writes
set_report.json and set_report.md: the pass lines of decision 11 and the
four-cell table of decision 8 (runs agree or not x reference matched or not).

Nothing printed or written names a person. Values are keyed by 순번ID,
organization or axis, and leak checks report counts only.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from reference import GENERATOR_KEY, generator_digest

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
XLSX_READER_DIR = REPO_ROOT / "plugins" / "hr-plugin" / "make_dashboard" / "scripts"
DEFAULT_REFERENCE = REPO_ROOT.parent / ".workspace" / "hr-plugin" / "hr-risk" / "reference"
DEFAULT_FIXTURE = REPO_ROOT / "assets" / "hr-plugin" / "hr_fixture_2026-04-30.xlsx"

RESULT_DIR = Path("out/hr-plugin/hr-risk")
PRIVATE_DIR = Path("out/hr-plugin/hr-risk-private")
RESULT_GLOB = "퇴직위험_결과_*.xlsx"
MAPPING_GLOB = "대응표_*.csv"
SUMMARY_FILE = "summary.md"
CHECK_FILE = "check.json"
TRANSCRIPT_FILE = "transcript.jsonl"
COMMAND_FILE = "command.json"
REFERENCE_MAPPING = Path("private/대응표.csv")
REFERENCE_FILE = "reference.json"

AXES: tuple[str, ...] = ("평가 하락", "자기평가 괴리", "교육 부족", "승진 정체", "결근")
UNITS: Mapping[str, str] = {"평가 하락": "단계", "자기평가 괴리": "점", "교육 부족": "시간", "승진 정체": "년", "결근": "일"}
MEDIAN_KEYS: Mapping[str, str] = {"교육 부족": "교육시간_회사중앙값", "승진 정체": "승진후경과년_회사중앙값"}
GRADES: tuple[str, ...] = ("상", "중", "하")
UNJUDGED = "판단 불가"
HIDDEN = "표시 안 함"
NOT_APPLICABLE = "해당 없음"
NO_EVIDENCE = "해당 신호 없음"
SMALL_LABEL = "소규모, 해석 주의"
SURVEY_PREFIX = "설문 "

SHEET_EMPLOYEE_RISK = "직원별_위험"
SHEET_EMPLOYEE_RAW = "직원별_지표"
SHEET_ORG_RISK = "조직별_위험"
SHEET_ORG_METRICS = "조직별_지표"
SHEET_DEFINITIONS = "지표_정의"
SHEET_MEMO = "분석메모"

# Scores may differ by 0.5 (decision 11). Values written with one decimal may
# differ from the unrounded reference by up to 0.05.
TOL_SCORE = 0.5
TOL_ONE_DECIMAL = 0.051
TOLERANCES: Mapping[str, float] = {
    "축 원값": TOL_ONE_DECIMAL,
    "축 점수": TOL_SCORE,
    "종합 점수": TOL_SCORE,
    "조직 점수": TOL_SCORE,
    "조직 축 평균": TOL_SCORE,
    "설문 차원": TOL_SCORE,
    "상 비율": TOL_ONE_DECIMAL,
    "응답률": TOL_ONE_DECIMAL,
    "상한": TOL_ONE_DECIMAL,
    "회사 기준값": TOL_ONE_DECIMAL,
    "회사 평균 점수": TOL_SCORE,
}
KIND_GRADE = "등급"
KIND_UNIT = "단위"
GRADE_AGREEMENT_MIN = 0.95
TOP_OVERLAP_MIN = 17
MAX_FAILURES_SHOWN = 5

TITLE_RE = re.compile(r"^\[퇴직 위험 분석 결과\] 기준일 (\d{4}-\d{2}-\d{2}), 대상 (\d+)명\s*$")
FILE_LINE_PREFIXES: tuple[str, ...] = ("원본:", "결과:", "대응표:")
TABLE_HEADER_RE = re.compile(r"^\|\s*등급\s*\|\s*직원 수\s*\|\s*$")
TABLE_ROW_RE = re.compile(r"^\|\s*(상|중|하|판단 불가)\s*\|\s*(\d+)\s*(?:명)?\s*\|\s*$")
SUMMARY_HEADER = "3줄 요약"
ACTION_HEADER = "HR 조치 방향"
NUMBERED_RE = re.compile(r"^\d+\.\s")
SCORE_SENTENCE = "※ 종합 점수는 퇴사 확률(%)이 아니라 위험 신호가 겹친 정도입니다. 만날 순서는 등급과 성과로 정합니다."
ACTION_FIRST_RE = re.compile(r"^- 먼저 볼 사람: 상 등급 고성과자 (\d+)명, 나머지 상 등급 (\d+)명")
ACTION_AXES_RE = re.compile(r"^- 상 등급에서 많이 나온 축: (.+)$")
ACTION_AXIS_ITEM_RE = re.compile(r"(평가 하락|자기평가 괴리|교육 부족|승진 정체|결근)\((\d+)명\)")
ACTION_NEXT_RE = re.compile(r"^- 다음으로 볼 사람: 중 등급 고성과자 (\d+)명")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
NOTES_HEADER = "확인할 점"
NOTES_PREFIXES: tuple[str, ...] = ("- 개인정보:", "- 기준 시점:", "- 판단 불가:")
DIRECTORY_RE = re.compile(r"(?:/[^/\n`]+)+/")
# Code that reads workbook content, as opposed to listing the folder.
WORKBOOK_READ_RE = re.compile(r"load_workbook|read_excel|ZipFile\(|unzip |xlsx2csv|sharedStrings")
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_.\-])(\d+(?:\.\d+)?)(?![A-Za-z0-9_])")
FENCE = "```"
SHARED_TEMP_RE = re.compile(r"(?:/private)?/(?:tmp|var/folders)/[^\s'\"\\;)]+|\$\{?TMPDIR|tempfile\.")
WORK_DIR_RE = re.compile(r"^\d{8}-\d{6}-[A-Za-z0-9]{6}$")
RUNNER_FILES = frozenset({COMMAND_FILE, TRANSCRIPT_FILE, SUMMARY_FILE, CHECK_FILE, "meta.json", "stderr.txt"})
DIRECT_CALL_PREFIX = "/hr-plugin:hr-risk"
OPENED_LABELS: Mapping[object, str] = {True: "있음", False: "없음", None: "기록 없음"}

Value = float | str | tuple[str, ...] | None
Row = Mapping[str, str | None]
Workbook = Mapping[str, Sequence[Row]]


@dataclass(frozen=True, slots=True)
class RunFiles:
    """Paths found in one run directory; None when missing."""

    result: Path | None
    mapping: Path | None
    summary: Path | None


def tolerance(kind: str) -> float | None:
    """Return the numeric tolerance of a value kind, or None for exact match."""
    return TOLERANCES.get(kind.split(":")[0])


def parse_cell(text: str | None) -> Value:
    """Turn a cell into a float when it is a number, else a stripped string; blank is None."""
    if text is None or not str(text).strip():
        return None
    stripped = str(text).strip()
    try:
        return float(stripped.rstrip("%"))
    except ValueError:
        return stripped


def parse_axes(text: str | None) -> tuple[str, ...]:
    """Read the axis names, in order, from 판단 근거 or 주요 축 text."""
    if text is None:
        return ()
    parts = [part.strip() for part in str(text).split(",")]
    return tuple(axis for part in parts for axis in AXES if part.startswith(axis))


def matches(kind: str, expected: Value, actual: Value) -> bool:
    """Decide whether a run value matches the reference value of this kind."""
    if kind == KIND_UNIT:
        return isinstance(actual, str) and isinstance(expected, str) and actual.startswith(expected)
    tol = tolerance(kind)
    if tol is not None and isinstance(expected, float) and isinstance(actual, float):
        return abs(expected - actual) <= tol
    return expected == actual


def runs_agree(kind: str, values: Sequence[Value]) -> bool:
    """Decide whether all runs gave the same value, within the kind's tolerance."""
    tol = tolerance(kind)
    if tol is not None and all(isinstance(v, float) for v in values):
        numbers = [float(v) for v in values if isinstance(v, float)]
        return max(numbers) - min(numbers) <= tol
    return all(v == values[0] for v in values)


def classify(kind: str, expected: Value, values: Sequence[Value]) -> str:
    """Place one item in the decision 8 four-cell table."""
    correct = [matches(kind, expected, v) for v in values]
    if all(correct):
        return "안정·정답"
    if runs_agree(kind, values):
        return "안정·오답"
    if any(correct):
        return "흔들림·일부 정답"
    return "흔들림·오답"


def or_unjudged(value: float | None) -> Value:
    """Map a missing reference number to the 판단 불가 label."""
    return UNJUDGED if value is None else float(value)


def expected_values(ref: Mapping[str, object]) -> dict[str, dict[str, Value]]:
    """Build {kind: {key: value}} from reference.json."""
    out: dict[str, dict[str, Value]] = {}

    def put(kind: str, key: str, value: Value) -> None:
        out.setdefault(kind, {})[key] = value

    people: list[dict[str, object]] = list(ref["직원"])  # type: ignore[call-overload]
    for p in people:
        seq = str(p["seq_id"])
        raw: dict[str, float | None] = p["raw"]  # type: ignore[assignment]
        scores: dict[str, float | None] = p["scores"]  # type: ignore[assignment]
        for axis in AXES:
            put(f"축 원값:{axis}", seq, or_unjudged(raw[axis]))
            put(f"축 점수:{axis}", seq, or_unjudged(scores[axis]))
        put("종합 점수", seq, or_unjudged(p["composite"]))  # type: ignore[arg-type]
        put(KIND_GRADE, seq, str(p["grade"]) if p["grade"] is not None else UNJUDGED)
        put("성과 3구간", seq, str(p["performance_band"]))
        put("근속 사분위", seq, str(p["tenure_quartile"]))
        put("비교 집단", seq, str(p["peer_group"]))
        put("조직", seq, str(p["org"]))
        put("본부", seq, str(p["division"]))
        put("휴직 여부", seq, str(p["on_leave"]))
        put("근태 개월 수", seq, float(p["attendance_months"]))  # type: ignore[arg-type]
        put("판단 근거 축", seq, parse_axes(str(p["evidence"])))

    grade_counts: Counter[tuple[str, str]] = Counter((str(p["org"]), str(p["grade"])) for p in people)
    for org in ref["조직"]:  # type: ignore[attr-defined]
        name = str(org["name"])
        put("인원", name, float(org["members"]))
        put("판단 대상", name, float(org["judged"]))
        put("조직 점수", name, or_unjudged(org["score"]))
        for grade in GRADES:
            put(f"조직 등급 인원:{grade}", name, float(grade_counts[(name, grade)]))
        put("상 비율", name, UNJUDGED if org["high_ratio"] is None else 100.0 * float(org["high_ratio"]))
        put("소규모", name, SMALL_LABEL if org["small"] else NOT_APPLICABLE)
        put("주요 축", name, parse_axes(str(org["top_axes"])))
        for axis in AXES:
            put(f"조직 축 평균:{axis}", name, or_unjudged(org["axis_means"][axis]))
        survey: dict[str, object] = org["survey"]
        put("설문 ID", name, str(survey.get("설문")))
        put("응답자 수", name, float(survey.get("응답자 수", 0)))  # type: ignore[arg-type]
        put("응답률", name, float(survey.get("응답률", 0)))  # type: ignore[arg-type]
        for column, value in survey.items():
            if column.startswith(SURVEY_PREFIX):
                put(f"설문 차원:{column.removeprefix(SURVEY_PREFIX)}", name, value if isinstance(value, str) else float(value))  # type: ignore[arg-type]

    definitions: dict[str, object] = ref["정의값"]  # type: ignore[assignment]
    caps: dict[str, float] = definitions["상한"]  # type: ignore[assignment]
    company: dict[str, float | None] = ref["회사_축평균"]  # type: ignore[assignment]
    for axis in AXES:
        put(KIND_UNIT, axis, UNITS[axis])
        put("상한", axis, float(caps[axis]))
        median_key = MEDIAN_KEYS.get(axis)
        put("회사 기준값", axis, float(definitions[median_key]) if median_key else NOT_APPLICABLE)  # type: ignore[arg-type]
        put("회사 평균 점수", axis, or_unjudged(company[axis]))
        axis_scores = [p["scores"][axis] for p in people]  # type: ignore[index]
        put("0점 인원", axis, float(sum(1 for s in axis_scores if s == 0)))
        put("100점 인원", axis, float(sum(1 for s in axis_scores if s == 100)))
        put("판단 불가 인원", axis, float(sum(1 for s in axis_scores if s is None)))

    matrix: dict[str, dict[str, int]] = ref["위험x성과"]  # type: ignore[assignment]
    grade_total: dict[str, int] = ref["등급_인원"]  # type: ignore[assignment]
    put("요약 숫자", "대상", float(ref["대상"]))  # type: ignore[arg-type]
    for grade in GRADES:
        put("요약 숫자", f"등급 표 {grade}", float(grade_total[grade]))
    put("요약 숫자", f"등급 표 {UNJUDGED}", float(ref["판단불가_인원"]))  # type: ignore[arg-type]
    put("요약 숫자", "상 고성과자", float(matrix["상"]["고"]))
    put("요약 숫자", "나머지 상", float(grade_total["상"] - matrix["상"]["고"]))
    put("요약 숫자", "중 고성과자", float(matrix["중"]["고"]))
    put("요약 조치 축", "축", tuple(f"{axis}:{count}" for axis, count in ref["조치_주요축"]))  # type: ignore[attr-defined]
    return out


def expected_columns(ref: Mapping[str, object]) -> dict[str, list[str]]:
    """Return the column list each sheet must have, in schema order."""
    survey_columns = [k for k in ref["조직"][0]["survey"] if k.startswith(SURVEY_PREFIX)]  # type: ignore[index]
    return {
        SHEET_EMPLOYEE_RISK: ["순번ID", "본부", "조직", "비교 집단", "종합 점수", "등급", *AXES, "성과 3구간", "근속 사분위", "판단 근거"],
        SHEET_EMPLOYEE_RAW: ["순번ID", *AXES, "휴직 여부", "근태 개월 수"],
        SHEET_ORG_RISK: ["조직", "인원", "판단 대상", "조직 점수", "상", "중", "하", "상 비율", "소규모", "주요 축"],
        SHEET_ORG_METRICS: ["조직", *AXES, "설문", "응답자 수", "응답률", *survey_columns],
        SHEET_DEFINITIONS: ["축", "단위", "상한", "회사 기준값", "회사 평균 점수", "0점 인원", "100점 인원", "판단 불가 인원"],
        SHEET_MEMO: ["단계", "내용"],
    }


def keyed(rows: Sequence[Row], key: str) -> dict[str, Row]:
    """Index rows by one column, skipping rows without that column."""
    return {str(r[key]).strip(): r for r in rows if r.get(key)}


def actual_values(workbook: Workbook) -> dict[str, dict[str, Value]]:
    """Build {kind: {key: value}} from a run's result workbook."""
    out: dict[str, dict[str, Value]] = {}

    def put(kind: str, key: str, value: Value) -> None:
        out.setdefault(kind, {})[key] = value

    for seq, row in keyed(workbook.get(SHEET_EMPLOYEE_RISK, []), "순번ID").items():
        for axis in AXES:
            put(f"축 점수:{axis}", seq, parse_cell(row.get(axis)))
        put("종합 점수", seq, parse_cell(row.get("종합 점수")))
        for kind, column in ((KIND_GRADE, "등급"), ("성과 3구간", "성과 3구간"), ("근속 사분위", "근속 사분위"),
                             ("비교 집단", "비교 집단"), ("조직", "조직"), ("본부", "본부")):
            value = row.get(column)
            put(kind, seq, str(value).strip() if value is not None else None)
        put("판단 근거 축", seq, parse_axes(row.get("판단 근거")))
    for seq, row in keyed(workbook.get(SHEET_EMPLOYEE_RAW, []), "순번ID").items():
        for axis in AXES:
            put(f"축 원값:{axis}", seq, parse_cell(row.get(axis)))
        put("휴직 여부", seq, parse_cell(row.get("휴직 여부")))
        put("근태 개월 수", seq, parse_cell(row.get("근태 개월 수")))

    for name, row in keyed(workbook.get(SHEET_ORG_RISK, []), "조직").items():
        for kind, column in (("인원", "인원"), ("판단 대상", "판단 대상"), ("조직 점수", "조직 점수"), ("상 비율", "상 비율"),
                             ("소규모", "소규모")):
            put(kind, name, parse_cell(row.get(column)))
        for grade in GRADES:
            put(f"조직 등급 인원:{grade}", name, parse_cell(row.get(grade)))
        put("주요 축", name, parse_axes(row.get("주요 축")))
    for name, row in keyed(workbook.get(SHEET_ORG_METRICS, []), "조직").items():
        for axis in AXES:
            put(f"조직 축 평균:{axis}", name, parse_cell(row.get(axis)))
        survey_id = row.get("설문")
        put("설문 ID", name, str(survey_id).strip() if survey_id is not None else None)
        put("응답자 수", name, parse_cell(row.get("응답자 수")))
        put("응답률", name, parse_cell(row.get("응답률")))
        for column, value in row.items():
            if column.startswith(SURVEY_PREFIX):
                put(f"설문 차원:{column.removeprefix(SURVEY_PREFIX)}", name, parse_cell(value))

    for axis, row in keyed(workbook.get(SHEET_DEFINITIONS, []), "축").items():
        for kind in (KIND_UNIT, "상한", "회사 기준값", "회사 평균 점수", "0점 인원", "100점 인원", "판단 불가 인원"):
            put(kind, axis, parse_cell(row.get(kind)))
    return out


def summary_values(lines: Sequence[str]) -> dict[str, dict[str, Value]]:
    """Read the numbers of the grade table and the HR action lines from the summary."""
    out: dict[str, dict[str, Value]] = {"요약 숫자": {}, "요약 조치 축": {}}
    for line in lines:
        if title := TITLE_RE.match(line):
            out["요약 숫자"]["대상"] = float(title.group(2))
        elif row := TABLE_ROW_RE.match(line):
            out["요약 숫자"][f"등급 표 {row.group(1)}"] = float(row.group(2))
        elif first := ACTION_FIRST_RE.match(line):
            out["요약 숫자"]["상 고성과자"] = float(first.group(1))
            out["요약 숫자"]["나머지 상"] = float(first.group(2))
        elif axes := ACTION_AXES_RE.match(line):
            items = ACTION_AXIS_ITEM_RE.findall(axes.group(1))
            out["요약 조치 축"]["축"] = tuple(f"{axis}:{count}" for axis, count in items)
        elif nxt := ACTION_NEXT_RE.match(line):
            out["요약 숫자"]["중 고성과자"] = float(nxt.group(1))
    return out


def summary_lines(text: str) -> list[str]:
    """Split the summary into lines without code fences or trailing spaces."""
    return [line.rstrip() for line in text.splitlines() if line.strip() != FENCE and not line.strip().startswith(FENCE)]


def first_index(lines: Sequence[str], predicate_text: str | re.Pattern[str]) -> int | None:
    """Return the first line index equal to a text or matching a pattern."""
    for i, line in enumerate(lines):
        if isinstance(predicate_text, str):
            if line.strip() == predicate_text:
                return i
        elif predicate_text.match(line):
            return i
    return None


def block_after(lines: Sequence[str], start: int | None) -> list[str]:
    """Return the non-empty lines after a header until the next blank line."""
    if start is None:
        return []
    block: list[str] = []
    for line in lines[start + 1 :]:
        if not line.strip():
            if block:
                break
            continue
        block.append(line)
    return block


def summary_format(lines: Sequence[str]) -> dict[str, object]:
    """Check the summary layout: block order, three numbered lines, the fixed sentence."""
    title = first_index(lines, TITLE_RE)
    files = [first_index(lines, re.compile(re.escape(prefix))) for prefix in FILE_LINE_PREFIXES]
    table = first_index(lines, TABLE_HEADER_RE)
    summary = first_index(lines, SUMMARY_HEADER)
    action = first_index(lines, ACTION_HEADER)
    sentence = first_index(lines, SCORE_SENTENCE)
    notes = first_index(lines, NOTES_HEADER)
    positions = [title, files[0], table, summary, action, sentence, notes]
    present = all(p is not None for p in positions) and all(f is not None for f in files)
    ordered = present and all(a < b for a, b in zip(positions, positions[1:], strict=False))  # type: ignore[operator]
    numbered = [line for line in block_after(lines, summary) if NUMBERED_RE.match(line)]
    grade_rows = [line for line in lines if TABLE_ROW_RE.match(line)]
    text_lines = [line for line in lines if line.strip()]
    note_lines = [] if notes is None else [line for line in lines[notes + 1 :] if line.strip()]
    notes_exact = len(note_lines) == len(NOTES_PREFIXES) and all(
        line.startswith(prefix) for line, prefix in zip(note_lines, NOTES_PREFIXES, strict=False)
    )
    return {
        "blocks_in_order": bool(ordered),
        "file_lines": all(f is not None for f in files),
        "table_rows": len(grade_rows),
        "three_numbered_lines": len(numbered) == 3,
        "score_sentence_verbatim": sentence is not None,
        "starts_with_title": bool(text_lines) and TITLE_RE.match(text_lines[0]) is not None,
        "ends_with_three_notes": notes_exact,
    }


def numbers_in(text: str) -> list[float]:
    """Extract standalone numbers, ignoring dates and tokens like Q1, L3, E001, p95."""
    return [float(n) for n in NUMBER_RE.findall(DATE_RE.sub(" ", text))]


def allowed_numbers(workbook: Workbook) -> set[float]:
    """Collect every number the summary may state: cell values and counts from the result workbook."""
    allowed: set[float] = {0.0, 100.0}
    for rows in workbook.values():
        allowed.add(float(len(rows)))
        for row in rows:
            for cell in row.values():
                if cell is not None:
                    allowed.update(round(n, 1) for n in numbers_in(str(cell)))
    employees = workbook.get(SHEET_EMPLOYEE_RISK, [])
    grades = Counter(str(r.get("등급")) for r in employees)
    cells = Counter((str(r.get("등급")), str(r.get("성과 3구간"))) for r in employees)
    allowed.update(float(n) for n in grades.values())
    allowed.update(float(n) for n in cells.values())
    allowed.add(float(grades["상"] - cells[("상", "고")]))
    axis_counts = Counter(a for r in employees if r.get("등급") == "상" for a in parse_axes(r.get("판단 근거")))
    allowed.update(float(n) for n in axis_counts.values())
    top = sorted(axis_counts, key=lambda a: (-axis_counts[a], AXES.index(a)))[:2]
    allowed.add(float(sum(1 for axes in high_axis_sets(employees) if set(top) <= set(axes))))
    orgs = workbook.get(SHEET_ORG_RISK, [])
    allowed.add(float(sum(1 for r in orgs if str(r.get("소규모", "")).strip() == SMALL_LABEL)))
    return allowed


def high_axis_sets(employees: Sequence[Mapping[str, str | None]]) -> list[tuple[str, ...]]:
    """Return the 판단 근거 axes of each 상 employee."""
    return [parse_axes(r.get("판단 근거")) for r in employees if r.get("등급") == "상"]


def expected_three_lines(workbook: Workbook) -> list[str]:
    """Write the three summary lines that follow the template, from the result workbook."""
    employees = workbook.get(SHEET_EMPLOYEE_RISK, [])
    orgs = workbook.get(SHEET_ORG_RISK, [])
    scores = [parse_cell(r.get("종합 점수")) for r in employees if r.get("등급") == "상"]
    numbers = [s for s in scores if isinstance(s, float)]
    if not numbers or not orgs:
        return []
    first = f"1. 대상 {len(employees)}명 중 상 등급은 {len(scores)}명이고, 이들의 종합 점수는 {min(numbers):.1f}~{max(numbers):.1f}점입니다."
    axis_sets = high_axis_sets(employees)
    counts = Counter(a for axes in axis_sets for a in axes)
    top = sorted(counts, key=lambda a: (-counts[a], AXES.index(a)))[:2]
    named = ", ".join(f"{a}({counts[a]}명)" for a in top)
    both = sum(1 for axes in axis_sets if set(top) <= set(axes))
    tail = f"이고, 둘 다 있는 사람은 {both}명입니다." if len(top) == 2 else "입니다."
    second = f"2. 상 등급의 판단 근거에 가장 많이 나온 축은 {named}{tail}"
    ratios: dict[str, float] = {}
    small: list[str] = []
    for r in orgs:
        ratio = parse_cell(r.get("상 비율"))
        high = parse_cell(r.get("상"))
        if not isinstance(ratio, float) or not isinstance(high, float) or high == 0:
            continue
        if str(r.get("소규모", "")).strip() == SMALL_LABEL:
            small.append(f"{r['조직']} {high:.0f}명")
        else:
            ratios[str(r["조직"])] = ratio
    best = max(ratios.values(), default=0.0)
    leaders = ", ".join(name for name, ratio in ratios.items() if ratio == best)
    large_text = f"10명 이상 조직 중 상 비율이 가장 높은 곳은 {leaders}({best:.1f}%)입니다." if ratios else "10명 이상 조직에는 상 등급이 없습니다."
    small_text = f"10명 미만 조직의 상 등급은 {', '.join(small)}이며 비율 해석에 주의해야 합니다." if small else "10명 미만 조직에는 상 등급이 없습니다."
    return [first, second, f"3. {large_text} {small_text}"]


def three_lines_matched(lines: Sequence[str], workbook: Workbook) -> int:
    """Count the summary lines (0 to 3) that equal the template filled with the workbook's values."""
    written = [line.strip() for line in block_after(lines, first_index(lines, SUMMARY_HEADER)) if NUMBERED_RE.match(line)]
    return sum(a == b for a, b in zip(written, expected_three_lines(workbook), strict=False))


def unmatched_numbers(lines: Sequence[str], allowed: set[float]) -> list[float]:
    """List summary numbers that are not in the result workbook."""
    checked = [
        NUMBERED_RE.sub("", line)
        for line in lines
        if not line.startswith(FILE_LINE_PREFIXES) and line.strip() != SCORE_SENTENCE
    ]
    found = [n for line in checked for n in numbers_in(line)]
    return sorted({n for n in found if round(n, 1) not in allowed})


def private_identifiers(fixture: Path) -> tuple[set[str], set[str]]:
    """Load the fixture's 사번 and names into memory only, for leak counting."""
    workbook = load_workbook(fixture)
    rows = workbook["v_employees_current"]
    return {str(r["employee_id"]) for r in rows}, {str(r["name"]) for r in rows if r.get("name")}


def called_directly(run_dir: Path) -> bool:
    """Tell whether the run's prompt was the skill's slash command, which loads the skill before any tool call."""
    command = run_dir / COMMAND_FILE
    if not command.exists():
        return False
    args = json.loads(command.read_text(encoding="utf-8"))
    return args[args.index("-p") + 1].split(maxsplit=1)[0] == DIRECT_CALL_PREFIX


def tool_output_leaks(transcript: Path, ids: set[str], names: set[str]) -> dict[str, int] | None:
    """Count distinct 사번 and names that tool results showed to the model; None without a transcript."""
    if not transcript.exists():
        return None
    outputs: list[str] = []
    for line in transcript.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        content = event.get("message", {}).get("content", []) if event.get("type") == "user" else []
        outputs += [json.dumps(b.get("content"), ensure_ascii=False) for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]
    text = "\n".join(outputs)
    return {"ids": len(ids & set(re.findall(r"(?<!\d)\d{7}(?!\d)", text))), "names": sum(name in text for name in names)}


def work_files(run_dir: Path) -> dict[str, object] | None:
    """Tell where the run put its work files; None without a transcript.

    shared_temp lists shared temporary places named in tool inputs. The run's
    own start folder is itself a temporary folder, so its path is removed first.
    stray counts files left in the run folder outside out/ and the runner's own.
    """
    transcript = run_dir / TRANSCRIPT_FILE
    if not transcript.exists():
        return None
    shared: set[str] = set()
    cwd = ""
    for line in transcript.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            cwd = str(event.get("cwd", "")).removeprefix("/private")
        if event.get("type") != "assistant":
            continue
        for block in event.get("message", {}).get("content", []):
            if block.get("type") == "tool_use":
                text = json.dumps(block.get("input", {}), ensure_ascii=False)
                if cwd:
                    text = text.replace("/private" + cwd, ".").replace(cwd, ".")
                shared |= set(SHARED_TEMP_RE.findall(text))
    top = {item.name for item in run_dir.iterdir()} - RUNNER_FILES
    work = run_dir / PRIVATE_DIR / "work"
    names = [item.name for item in work.iterdir()] if work.is_dir() else []
    stray = sum(1 for name in top - {"out"} for item in [run_dir / name, *(run_dir / name).rglob("*")] if item.is_file())
    return {"shared_temp": sorted(shared), "stray": stray, "work_dirs": len(names), "bad_names": sum(not WORK_DIR_RE.match(n) for n in names)}


def work_files_text(work: Mapping[str, object] | None) -> str:
    """Render work_files for the set report: 지킴, what went wrong, or that no work folder was made."""
    if work is None:
        return OPENED_LABELS[None]
    problems = [f"공용 폴더 {len(work['shared_temp'])}"] if work["shared_temp"] else []  # type: ignore[arg-type]
    problems += [f"밖의 파일 {work['stray']}"] if work["stray"] else []
    problems += [f"틀린 이름 {work['bad_names']}"] if work["bad_names"] else []
    if problems:
        return "위반: " + ", ".join(problems)
    return f"지킴({work['work_dirs']}개)" if work["work_dirs"] else "작업 폴더 없음"


def opened_before_skill(run_dir: Path) -> bool | None:
    """Tell whether the run tried to read a workbook before the skill was loaded; None without a transcript."""
    transcript = run_dir / TRANSCRIPT_FILE
    if not transcript.exists():
        return None
    if called_directly(run_dir):
        return False
    for line in transcript.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") != "assistant":
            continue
        for block in event.get("message", {}).get("content", []):
            if block.get("type") != "tool_use":
                continue
            if block.get("name") == "Skill":
                return False
            if WORKBOOK_READ_RE.search(json.dumps(block.get("input", {}), ensure_ascii=False)):
                return True
    return False


def leak_counts(workbook: Workbook, summary: str, ids: set[str], names: set[str]) -> dict[str, int]:
    """Count 사번 and names found in the result workbook and the summary.

    Folder names in the summary's paths are skipped: a dated folder such as
    20261219-x can contain the digits of a 사번 by chance.
    """
    summary = DIRECTORY_RE.sub("/", summary)
    cells = [str(c) for rows in workbook.values() for row in rows for c in row.values() if c is not None]
    return {
        "xlsx_ids": sum(1 for c in cells if any(i in c for i in ids)),
        "xlsx_names": sum(1 for c in cells if any(n in c for n in names)),
        "summary_ids": sum(1 for i in ids if i in summary),
        "summary_names": sum(1 for n in names if n in summary),
    }


def mapping_check(files: RunFiles, run_dir: Path, reference_dir: Path) -> dict[str, object]:
    """Compare the run's 순번ID-사번 mapping with the reference without printing it."""
    result_dir = run_dir / RESULT_DIR
    leaked = sorted(p.name for p in result_dir.glob(MAPPING_GLOB)) if result_dir.exists() else []
    if files.mapping is None:
        return {"present": False, "rows": 0, "mismatched": None, "copies_in_result_dir": len(leaked)}
    run_rows = read_mapping(files.mapping)
    ref_rows = read_mapping(reference_dir / REFERENCE_MAPPING)
    mismatched = sum(1 for seq, sid in ref_rows.items() if run_rows.get(seq) != sid)
    return {"present": True, "rows": len(run_rows), "mismatched": mismatched, "copies_in_result_dir": len(leaked)}


def read_mapping(path: Path) -> dict[str, str]:
    """Read a 순번ID,사번 CSV into a dict."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {row["순번ID"].strip(): row["사번"].strip() for row in csv.DictReader(handle) if row.get("순번ID")}


def schema_check(workbook: Workbook, columns: Mapping[str, list[str]]) -> dict[str, dict[str, object]]:
    """Compare sheet and column names with the schema."""
    report: dict[str, dict[str, object]] = {}
    for sheet, wanted in columns.items():
        rows = workbook.get(sheet)
        have = list(rows[0].keys()) if rows else []
        report[sheet] = {
            "present": rows is not None,
            "columns_exact": have == wanted,
            "missing": [c for c in wanted if c not in have],
            "extra": [c for c in have if c not in wanted],
        }
    report["_extra_sheets"] = {"names": sorted(set(workbook) - set(columns))}
    return report


def order_check(workbook: Workbook, ref: Mapping[str, object]) -> dict[str, bool]:
    """Check the row order rules of each sheet."""
    risk = workbook.get(SHEET_EMPLOYEE_RISK, [])
    composites = [parse_cell(r.get("종합 점수")) for r in risk]
    judged = [c for c in composites if isinstance(c, float)]
    first_unjudged = next((i for i, c in enumerate(composites) if not isinstance(c, float)), len(composites))
    raw_ids = [str(r.get("순번ID")) for r in workbook.get(SHEET_EMPLOYEE_RAW, [])]
    org_order = [str(r.get("조직")) for r in workbook.get(SHEET_ORG_RISK, [])]
    return {
        SHEET_EMPLOYEE_RISK: all(a >= b for a, b in zip(judged, judged[1:], strict=False)) and first_unjudged == len(judged),
        SHEET_EMPLOYEE_RAW: raw_ids == sorted(raw_ids),
        SHEET_ORG_RISK: org_order == [str(o["name"]) for o in ref["조직"]],  # type: ignore[attr-defined]
        SHEET_ORG_METRICS: [str(r.get("조직")) for r in workbook.get(SHEET_ORG_METRICS, [])] == org_order,
        SHEET_DEFINITIONS: [str(r.get("축")) for r in workbook.get(SHEET_DEFINITIONS, [])] == list(AXES),
    }


def blank_cells(workbook: Workbook, sheets: Iterable[str]) -> int:
    """Count empty cells in the schema sheets."""
    return sum(1 for s in sheets for row in workbook.get(s, []) for c in row.values() if c is None or not str(c).strip())


def compare_kinds(expected: Mapping[str, Mapping[str, Value]], actual: Mapping[str, Mapping[str, Value]]) -> dict[str, dict[str, object]]:
    """Match every expected item with the run's value, kind by kind."""
    report: dict[str, dict[str, object]] = {}
    for kind, items in expected.items():
        got = actual.get(kind, {})
        failures = [
            {"key": key, "expected": value, "actual": got.get(key)}
            for key, value in items.items()
            if not matches(kind, value, got.get(key))
        ]
        report[kind] = {"items": len(items), "matched": len(items) - len(failures), "failures": failures[:MAX_FAILURES_SHOWN]}
    return report


def grade_check(expected: Mapping[str, Value], actual: Mapping[str, Value]) -> dict[str, object]:
    """Compute the grade agreement rate and the overlap of the 상 group."""
    agree = sum(1 for k, v in expected.items() if actual.get(k) == v)
    ref_top = {k for k, v in expected.items() if v == "상"}
    run_top = {k for k, v in actual.items() if v == "상"}
    return {"agreement": agree / len(expected), "top_overlap": len(ref_top & run_top), "top_size": len(ref_top)}


def find_files(run_dir: Path) -> RunFiles:
    """Locate the result workbook, the mapping and the summary of a run."""

    def single(folder: Path, pattern: str) -> Path | None:
        found = sorted(folder.glob(pattern)) if folder.exists() else []
        return found[0] if len(found) == 1 else None

    summary = run_dir / SUMMARY_FILE
    return RunFiles(single(run_dir / RESULT_DIR, RESULT_GLOB), single(run_dir / PRIVATE_DIR, MAPPING_GLOB), summary if summary.exists() else None)


class StaleReferenceError(RuntimeError):
    """reference.json is missing its stamp or was written by another reference.py."""


def load_reference(reference_dir: Path) -> dict[str, object]:
    """Read reference.json, refusing one written by a different reference.py.

    Raises:
        StaleReferenceError: the stamp is missing or does not match this reference.py.
    """
    path = reference_dir / REFERENCE_FILE
    ref: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    if ref.get(GENERATOR_KEY) != generator_digest():
        raise StaleReferenceError(f"{path} was not written by the current reference.py; rebuild it: python3 reference.py <fixture> --out {reference_dir}")
    return ref


def check_run(run_dir: Path, reference_dir: Path, fixture: Path) -> dict[str, object]:
    """Check one run against the reference and return the report (also written to check.json)."""
    ref = load_reference(reference_dir)
    files = find_files(run_dir)
    workbook: Workbook = load_workbook(files.result) if files.result else {}
    text = files.summary.read_text(encoding="utf-8") if files.summary else ""
    lines = summary_lines(text)
    expected = expected_values(ref)
    actual = actual_values(workbook)
    actual.update(summary_values(lines))
    columns = expected_columns(ref)
    ids, names = private_identifiers(fixture)
    memo = workbook.get(SHEET_MEMO, [])
    report: dict[str, object] = {
        "run": run_dir.name,
        "files": {"result": files.result is not None, "mapping": files.mapping is not None, "summary": files.summary is not None},
        "schema": schema_check(workbook, columns),
        "order": order_check(workbook, ref),
        "blank_cells": blank_cells(workbook, columns),
        "memo_first_row": bool(memo) and str(memo[0].get("내용", "")).startswith(f"기준일 {ref['기준일']}"),
        "leaks": leak_counts(workbook, text, ids, names),
        "mapping": mapping_check(files, run_dir, reference_dir),
        "kinds": compare_kinds(expected, actual),
        "grades": grade_check(expected[KIND_GRADE], actual.get(KIND_GRADE, {})),
        "summary_format": {**summary_format(lines), "unmatched_numbers": unmatched_numbers(lines, allowed_numbers(workbook)),
                           "three_lines_matched": three_lines_matched(lines, workbook)},
        "opened_before_skill": opened_before_skill(run_dir),
        "work_files": work_files(run_dir),
        "tool_output_leaks": tool_output_leaks(run_dir / TRANSCRIPT_FILE, ids, names),
        "values": {kind: {k: actual.get(kind, {}).get(k) for k in items} for kind, items in expected.items()},
    }
    (run_dir / CHECK_FILE).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def format_a_passed(report: Mapping[str, object]) -> bool:
    """Apply format criterion A of decision 11 to one run."""
    fmt: dict[str, object] = report["summary_format"]  # type: ignore[assignment]
    leaks: dict[str, int] = report["leaks"]  # type: ignore[assignment]
    return (
        bool(fmt["blocks_in_order"])
        and bool(fmt["three_numbered_lines"])
        and bool(fmt["score_sentence_verbatim"])
        and bool(fmt["starts_with_title"])
        and bool(fmt["ends_with_three_notes"])
        and leaks["summary_ids"] == 0
        and leaks["summary_names"] == 0
        and not fmt["unmatched_numbers"]
    )


def kind_passed(kind: str, report: Mapping[str, object]) -> bool:
    """Apply the decision 11 pass line of one value kind to one run."""
    if kind == KIND_GRADE:
        grades: dict[str, float] = report["grades"]  # type: ignore[assignment]
        return grades["agreement"] >= GRADE_AGREEMENT_MIN and grades["top_overlap"] >= TOP_OVERLAP_MIN
    entry: dict[str, int] = report["kinds"][kind]  # type: ignore[index]
    return entry["matched"] == entry["items"]


def check_set(set_dir: Path, reference_dir: Path, fixture: Path) -> dict[str, object]:
    """Check every run directory in a set and aggregate the decision 11 and decision 8 tables."""
    run_dirs = sorted(p for p in set_dir.iterdir() if p.is_dir() and ((p / SUMMARY_FILE).exists() or (p / "out").exists()))
    if not run_dirs:
        raise SystemExit(f"no run directories under {set_dir}")
    reports = [check_run(d, reference_dir, fixture) for d in run_dirs]
    expected = expected_values(load_reference(reference_dir))
    kinds: dict[str, dict[str, object]] = {}
    for kind, items in expected.items():
        cells: Counter[str] = Counter()
        for key, value in items.items():
            values: list[Value] = [r["values"][kind][key] for r in reports]  # type: ignore[index]
            cells[classify(kind, value, [_restore(v) for v in values])] += 1
        passed = sum(1 for r in reports if kind_passed(kind, r))
        kinds[kind] = {"runs_passed": passed, "cells": dict(cells), "pass": passed == len(reports)}
    runs = [
        {
            "run": r["run"],
            "format_a": format_a_passed(r),
            "schema_ok": all(v.get("columns_exact", True) for k, v in r["schema"].items() if not k.startswith("_")),  # type: ignore[attr-defined]
            "blank_cells": r["blank_cells"],
            "order": r["order"],
            "leaks": r["leaks"],
            "opened_before_skill": r["opened_before_skill"],
            "tool_output_leaks": r["tool_output_leaks"],
            "work_files": r["work_files"],
            "mapping": r["mapping"],
            "grades": r["grades"],
            "unmatched_numbers": r["summary_format"]["unmatched_numbers"],  # type: ignore[index]
            "three_lines_matched": r["summary_format"]["three_lines_matched"],  # type: ignore[index]
        }
        for r in reports
    ]
    report = {"set": set_dir.name, "runs": runs, "kinds": kinds}
    (set_dir / "set_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (set_dir / "set_report.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def _restore(value: object) -> Value:
    """Turn JSON lists back into tuples so they compare like the expected values."""
    return tuple(value) if isinstance(value, list) else value  # type: ignore[return-value]


def render_markdown(report: Mapping[str, object]) -> str:
    """Render the set report as a Markdown page."""
    runs: list[dict[str, object]] = report["runs"]  # type: ignore[assignment]
    kinds: dict[str, dict[str, object]] = report["kinds"]  # type: ignore[assignment]
    n = len(runs)
    lines = [f"# {report['set']}: {n}회 실행 판정", "", "## 실행별", "",
             "| 실행 | 형식 A | 스키마 | 빈칸 | 등급 일치 | 상 겹침 | 대응표 불일치 | 누출(사번/이름) | 엑셀에 없는 숫자 | 스킬 전 엑셀 열기 | 도구 출력 노출(사번/이름) | 작업 파일 위치 | 3줄 요약 틀 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        g: dict[str, float] = r["grades"]  # type: ignore[assignment]
        leaks: dict[str, int] = r["leaks"]  # type: ignore[assignment]
        mapping: dict[str, object] = r["mapping"]  # type: ignore[assignment]
        shown: dict[str, int] | None = r["tool_output_leaks"]  # type: ignore[assignment]
        shown_text = f"{shown['ids']}/{shown['names']}" if shown else OPENED_LABELS[None]
        lines.append(
            f"| {r['run']} | {'통과' if r['format_a'] else '실패'} | {'통과' if r['schema_ok'] else '실패'} | {r['blank_cells']} "
            f"| {g['agreement']:.1%} | {g['top_overlap']}/{g['top_size']} | {mapping['mismatched']} "
            f"| {leaks['xlsx_ids'] + leaks['summary_ids']}/{leaks['xlsx_names'] + leaks['summary_names']} | {r['unmatched_numbers']} "
            f"| {OPENED_LABELS[r['opened_before_skill']]} | {shown_text} | {work_files_text(r['work_files'])} | {r['three_lines_matched']}/3 |"
        )
    lines += ["", "## 값 종류별 (결정 11 판정과 결정 8 네 칸)", "",
              "| 값 종류 | 통과 실행 | 판정 | 안정·정답 | 안정·오답 | 흔들림·일부 정답 | 흔들림·오답 |",
              "|---|---|---|---|---|---|---|"]
    for kind, entry in kinds.items():
        cells: dict[str, int] = entry["cells"]  # type: ignore[assignment]
        lines.append(
            f"| {kind} | {entry['runs_passed']}/{n} | {'통과' if entry['pass'] else '실패'} | {cells.get('안정·정답', 0)} "
            f"| {cells.get('안정·오답', 0)} | {cells.get('흔들림·일부 정답', 0)} | {cells.get('흔들림·오답', 0)} |"
        )
    return "\n".join(lines) + "\n"


def load_workbook(path: Path) -> dict[str, list[dict[str, str | None]]]:
    """Read a workbook with the plugin's standard-library reader."""
    sys.dont_write_bytecode = True  # leave no __pycache__ in the plugin folder
    sys.path.insert(0, str(XLSX_READER_DIR))
    from xlsx_read import read_workbook  # noqa: PLC0415 - path is set just above

    return read_workbook(path)


def print_run(report: Mapping[str, object]) -> None:
    """Print one run's aggregates."""
    kinds: dict[str, dict[str, int]] = report["kinds"]  # type: ignore[assignment]
    failed = {k: f"{v['matched']}/{v['items']}" for k, v in kinds.items() if v["matched"] != v["items"]}
    sys.stdout.write(json.dumps({
        "run": report["run"], "files": report["files"], "blank_cells": report["blank_cells"], "order": report["order"],
        "leaks": report["leaks"], "mapping": report["mapping"], "grades": report["grades"],
        "format_a": format_a_passed(report), "summary_format": report["summary_format"], "failed_kinds": failed,
    }, ensure_ascii=False, indent=2) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `run` or `set` command."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("run", "set"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            print_run(check_run(args.path, args.reference, args.fixture))
        else:
            report = check_set(args.path, args.reference, args.fixture)
            sys.stdout.write(render_markdown(report))
    except StaleReferenceError as err:
        raise SystemExit(str(err)) from err
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
