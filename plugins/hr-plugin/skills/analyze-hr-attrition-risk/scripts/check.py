"""Result check: identifiers, numbers, and format of the files under result/.

An identifier in a file the script wrote is a bug (exit 4). Any problem in
the summary file, which Claude writes, is exit 5: fix it and run check again.
Messages name the file and the line or cell, never the identifier itself.
"""

import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import output
import schema
from errors import ExitCode, InputRejected
from schema import IdentifierKind
from xlsx_io import WorkbookError, iter_cells, read_workbook

__all__ = ["Identifiers", "Problem", "exit_code_for", "load_identifiers", "run_check", "scan_files"]

# Shorter identifiers collide with counts and ordinary words, so they are not searched.
MIN_IDENTIFIER_LENGTH: Final = 4
# Enough to locate a systematic leak without flooding the output.
MAX_PROBLEMS_PER_FILE: Final = 20

TITLE_PREFIX: Final = "# 퇴직 위험 분석 보고"
SECTIONS: Final = ("3줄 요약", "위험도 분류표", "판단 근거", "백테스트", "권장 조치 방향", "데이터 품질", "한계")
SUMMARY_SECTION: Final = SECTIONS[0]
SUMMARY_LINES: Final = 3
DECISION_SUPPORT: Final = "이 보고서는 HR 면담과 업무 점검을 위한 참고 자료입니다. 평가, 보상, 징계에 쓰지 않습니다."

_CODE_SPAN: Final = re.compile(r"`[^`]*`")
_DATE_LIKE: Final = re.compile(r"\d{4}-\d{2}(?:-\d{2})?")
_LABELLED_ID: Final = re.compile(r"[A-Za-z]+-\d+")
_LIST_MARKER: Final = re.compile(r"^\s*(?:\d+[.)]|[-*+])\s+")
_NUMBER: Final = re.compile(r"(?<![A-Za-z0-9_.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\s*%)?")
_NUMBERED_LINE: Final = re.compile(r"^\s*(\d+)\.\s+\S")
_PERCENT: Final = 100


@dataclass(frozen=True, slots=True)
class Problem:
    """One finding of the result check."""

    message: str
    exit_code: ExitCode


@dataclass(frozen=True, slots=True)
class Identifiers:
    """Search patterns for the identifiers in the input, one per kind."""

    patterns: Mapping[IdentifierKind, re.Pattern[str]]
    employee_numbers: frozenset[str]
    skipped_short: int

    def kinds_in(self, text: str) -> list[IdentifierKind]:
        """Return the kinds of identifier found in the text."""
        return [kind for kind, pattern in self.patterns.items() if pattern.search(text)]


def _pattern(values: Iterable[str], kind: IdentifierKind) -> re.Pattern[str] | None:
    ordered = sorted(set(values), key=len, reverse=True)
    if not ordered:
        return None
    alternation = "|".join(re.escape(value) for value in ordered)
    if kind is IdentifierKind.EMPLOYEE_NUMBER:
        return re.compile(rf"(?<![0-9A-Za-z])(?:{alternation})(?![0-9A-Za-z])")
    return re.compile(alternation)


def load_identifiers(input_path: Path) -> Identifiers:
    """Read the identifier columns of the employees sheet; nothing else is used.

    Raises:
        InputRejected: the workbook, the employees sheet, or its employee_id column is missing.
    """
    try:
        workbook = read_workbook(input_path)
    except WorkbookError as err:
        raise InputRejected(str(err)) from err
    sheet = workbook.get(schema.EMPLOYEES.name)
    if sheet is None:
        raise InputRejected(f"Sheet '{schema.EMPLOYEES.name}' not found. Sheets in the workbook: {', '.join(workbook)}")
    if "employee_id" not in sheet.header:
        raise InputRejected(f"Column 'employee_id' missing in sheet '{schema.EMPLOYEES.name}'.")
    values: dict[IdentifierKind, list[str]] = {kind: [] for kind in IdentifierKind}
    skipped = 0
    for column, kind in schema.IDENTIFIER_COLUMNS.items():
        if column not in sheet.header:
            continue
        index = sheet.header.index(column)
        for row in sheet.rows:
            value = (row[index] or "").strip()
            if len(value) >= MIN_IDENTIFIER_LENGTH or (kind is IdentifierKind.NAME and len(value) >= 2):
                values[kind].append(value)
            elif value:
                skipped += 1
    patterns = {kind: p for kind in IdentifierKind if (p := _pattern(values[kind], kind)) is not None}
    return Identifiers(patterns, frozenset(values[IdentifierKind.EMPLOYEE_NUMBER]), skipped)


def _scan_file(path: Path, label: str, identifiers: Identifiers, exit_code: ExitCode) -> list[Problem]:
    problems: list[Problem] = []
    if path.suffix == ".xlsx":
        try:
            cells = list(iter_cells(path))
        except WorkbookError:
            return [Problem(f"{label} cannot be read as a workbook.", exit_code)]
        for sheet, reference, text in cells:
            problems.extend(
                Problem(f"Identifier found in {label}, sheet '{sheet}', cell {reference} ({kind.value}).", exit_code)
                for kind in identifiers.kinds_in(text)
            )
    else:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            return [Problem(f"{label} cannot be read as text; remove it from result/.", exit_code)]
        for number, line in enumerate(lines, start=1):
            problems.extend(
                Problem(f"Identifier found in {label} line {number} ({kind.value}).", exit_code)
                for kind in identifiers.kinds_in(line)
            )
    if len(problems) > MAX_PROBLEMS_PER_FILE:
        hidden = len(problems) - MAX_PROBLEMS_PER_FILE
        problems = [*problems[:MAX_PROBLEMS_PER_FILE], Problem(f"{label}: {hidden} more identifier findings.", exit_code)]
    return problems


def scan_files(result_dir: Path, identifiers: Identifiers, only: Iterable[str] | None = None) -> list[Problem]:
    """Search every file under result/ (or only the named ones) for identifiers."""
    wanted = set(only) if only is not None else None
    problems: list[Problem] = []
    for path in sorted(p for p in result_dir.rglob("*") if p.is_file()):
        if wanted is not None and path.name not in wanted:
            continue
        written_by_script = output.is_script_written(path.name)
        exit_code = ExitCode.IDENTIFIER_IN_SCRIPT_OUTPUT if written_by_script else ExitCode.SUMMARY_FAILED_CHECK
        label = f"{output.RESULT_DIR}/{path.relative_to(result_dir).as_posix()}"
        problems.extend(_scan_file(path, label, identifiers, exit_code))
    return problems


# --- numbers -----------------------------------------------------------------


def _number_matches(text: str) -> Iterator[re.Match[str]]:
    """Yield the numbers a reader sees in text, skipping code spans, dates and labelled IDs."""
    for pattern in (_CODE_SPAN, _DATE_LIKE, _LABELLED_ID):
        text = pattern.sub(" ", text)
    yield from _NUMBER.finditer(text)


def _match_value(match: re.Match[str]) -> tuple[float, int]:
    whole, fraction = match.group(1).replace(",", ""), match.group(2) or ""
    return float(whole + fraction), max(len(fraction) - 1, 0)


def _json_numbers(value: object) -> list[float]:
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, str):
        # The scripts write sentences such as the reasons in high_risk; a number copied
        # from one of them is as much from analysis.json as a numeric field.
        return [_match_value(match)[0] for match in _number_matches(value)]
    if isinstance(value, Mapping):
        return [n for item in value.values() for n in _json_numbers(item)]
    if isinstance(value, list):
        return [n for item in value for n in _json_numbers(item)]
    return []


def _matches(shown: float, decimals: int, numbers: Sequence[float]) -> bool:
    tolerance = 0.5 * 10**-decimals + 1e-9
    return any(abs(number - shown) <= tolerance for number in numbers)


def _check_numbers(lines: Sequence[str], analysis: Mapping[str, object], identifiers: Identifiers) -> list[Problem]:
    numbers = _json_numbers(analysis)
    problems: list[Problem] = []
    for line_number, line in enumerate(lines, start=1):
        if line.lstrip().startswith("#"):
            continue
        for match in _number_matches(_LIST_MARKER.sub("", line)):
            if match.group(1).replace(",", "") in identifiers.employee_numbers:
                continue  # reported by the identifier scan, without the value
            shown, decimals = _match_value(match)
            percent = match.group(3)
            found = _matches(shown, decimals, numbers) or (
                percent is not None and _matches(shown / _PERCENT, decimals + 2, numbers)
            )
            if not found:
                token = match.group(0).strip()
                problems.append(
                    Problem(
                        f"summary file line {line_number}: number '{token}' does not appear in the analysis file.",
                        ExitCode.SUMMARY_FAILED_CHECK,
                    )
                )
    return problems


# --- format ------------------------------------------------------------------


def _check_format(lines: Sequence[str], reference_date: str) -> list[Problem]:
    problems: list[str] = []
    first = next((line.strip() for line in lines if line.strip()), "")
    if not first.startswith(TITLE_PREFIX) or reference_date not in first:
        problems.append(f"summary file: the first line must be '{TITLE_PREFIX} (기준일 {reference_date})'.")

    headings = [(index, line[3:].strip()) for index, line in enumerate(lines) if line.startswith("## ")]
    positions = []
    for section in SECTIONS:
        found = [index for index, title in headings if title == section]
        if not found:
            problems.append(f"summary file: section '{section}' is missing.")
        else:
            positions.append(found[0])
    if positions != sorted(positions):
        problems.append(f"summary file: sections must appear in this order: {', '.join(SECTIONS)}.")

    start = next((index for index, title in headings if title == SUMMARY_SECTION), None)
    if start is not None:
        end = next((index for index, _ in headings if index > start), len(lines))
        body = [(index, line) for index, line in enumerate(lines[start + 1 : end], start=start + 2) if line.strip()]
        numbered = [(index, int(m.group(1))) for index, line in body if (m := _NUMBERED_LINE.match(line))]
        if len(numbered) != SUMMARY_LINES or [n for _, n in numbered] != list(range(1, SUMMARY_LINES + 1)):
            problems.append(
                f"summary file: section '{SUMMARY_SECTION}' has {len(numbered)} numbered lines; "
                f"it needs exactly {SUMMARY_LINES}, numbered 1 to {SUMMARY_LINES}."
            )
        numbered_lines = {index for index, _ in numbered}
        problems.extend(
            f"summary file line {index}: section '{SUMMARY_SECTION}' allows only its numbered lines."
            for index, _ in body
            if index not in numbered_lines
        )

    if DECISION_SUPPORT not in " ".join(" ".join(lines).split()):
        problems.append(f"summary file: the sentence '{DECISION_SUPPORT}' is missing.")
    return [Problem(message, ExitCode.SUMMARY_FAILED_CHECK) for message in problems]


# --- entry point -------------------------------------------------------------


def run_check(run_folder: Path, input_path: Path) -> list[Problem]:
    """Check every file under result/ and return all problems found.

    Raises:
        InputRejected: the run folder has not exactly one analysis file, or the input cannot be read.
    """
    result_dir = run_folder / output.RESULT_DIR
    found = sorted(result_dir.glob(f"{output.ANALYSIS_PREFIX}*.json")) if result_dir.is_dir() else []
    if len(found) != 1:
        raise InputRejected(
            f"Expected one {output.ANALYSIS_PREFIX}<date>.json in '{result_dir}', found {len(found)}. "
            "Run analyze first, or pass the run folder it printed."
        )
    analysis_path = found[0]
    names = output.RunNames.from_analysis_file(analysis_path.name)
    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
    identifiers = load_identifiers(input_path)
    problems = scan_files(result_dir, identifiers)

    summary_path = result_dir / names.summary
    if not summary_path.is_file():
        problems.append(
            Problem(
                f"{output.RESULT_DIR}/{names.summary} not found. Write it with the template, then run check again.",
                ExitCode.SUMMARY_FAILED_CHECK,
            )
        )
        return problems
    lines = summary_path.read_text(encoding="utf-8").splitlines()
    problems.extend(_check_numbers(lines, analysis, identifiers))
    problems.extend(_check_format(lines, str(analysis["reference_date"])))
    return problems


def exit_code_for(problems: Sequence[Problem]) -> ExitCode:
    """Exit 4 if a script-written file leaked an identifier, else 5 for any problem, else 0."""
    codes = {problem.exit_code for problem in problems}
    if ExitCode.IDENTIFIER_IN_SCRIPT_OUTPUT in codes:
        return ExitCode.IDENTIFIER_IN_SCRIPT_OUTPUT
    return ExitCode.SUMMARY_FAILED_CHECK if codes else ExitCode.OK
