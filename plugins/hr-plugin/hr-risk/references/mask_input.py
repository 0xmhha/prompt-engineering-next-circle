"""Write a pseudonymized copy of an HR workbook for hr-risk.

Usage:
    python3 -IB mask_input.py <원본.xlsx> --out <가명 파일.xlsx> --mapping <대응표.csv> --key <키 파일>

The copy keeps only the sheets and columns that 입력규격.json reads. Employee IDs
become 순번ID (E001, E002, ...) in the order of HMAC-SHA256(key, employee ID), so
the order cannot be rebuilt from a list of employee IDs without the key. A record
ID that contains its row's employee ID gets the same replacement. Everything else
is copied as is: sheet order, column order, Excel row numbers, values and styles.

After writing, the copy is checked against the source: the source is unchanged,
the mapping is one to one, mapping the copy back gives the source values, no
source employee ID or name is left, and no column outside the spec is present.
On any failure the copy and the mapping are deleted.

Cell values are never printed, only sheet and column names and counts.
Standard library only. Exit codes: 0 통과, 4 멈춤.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

# `python3 -I` leaves this folder off sys.path; the reader lives beside this file.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_input as ci  # noqa: E402

ID_COLUMN = "employee_id"
NAME_HEADERS = frozenset({"name", "이름", "성명", "employee_name"})
SEQ_PREFIX = "E"
SEQ_MIN_WIDTH = 3
KEY_BYTES = 32
PRIVATE_FILE_MODE = 0o600
PRIVATE_DIR_MODE = 0o700
MAPPING_HEADER = ("순번ID", "사번")
PASS, STOP = "통과", "멈춤"
EXIT_CODES = {PASS: 0, STOP: 4}
ERROR_TEXT = "#N/A"
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPE_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
TYPE_BOOK = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
TYPE_STYLES = "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"
STYLES_PART = "xl/styles.xml"


class MaskError(Exception):
    """A reason to stop. The message names sheets, columns and counts, never values."""


@dataclass(frozen=True, slots=True)
class Cell:
    value: object
    style: str | None


@dataclass(slots=True)
class Sheet:
    """One copied sheet: kept headers in source order and rows keyed by Excel row number."""

    name: str
    header_row: int
    headers: list[Cell]
    rows: list[tuple[int, list[Cell | None]]]
    dropped: int

    @property
    def names(self) -> list[str]:
        return [str(c.value).strip() for c in self.headers]


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_grid(root: ET.Element, shared: list[str]) -> list[tuple[int, dict[int, Cell]]]:
    """Read cells the way check_input.read_sheet does, keeping each cell's style."""
    grid: list[tuple[int, dict[int, Cell]]] = []
    for number, row in enumerate(root.iter(ci.MAIN + "row"), 1):
        cells: dict[int, Cell] = {}
        for position, cell in enumerate(row.iter(ci.MAIN + "c"), 1):
            value = ci.cell_value(cell, shared)
            if value is not None:
                cells[ci.column_index(cell.get("r")) if cell.get("r") else position] = Cell(value, cell.get("s"))
        if cells:
            grid.append((int(row.get("r", number)), cells))
    return grid


def project(name: str, grid: list[tuple[int, dict[int, Cell]]], wanted: set[str]) -> Sheet:
    """Keep the spec's columns; rows whose kept cells are all empty cannot be copied."""
    if not grid:
        return Sheet(name, 1, [], [], 0)
    header_row, header = grid[0]
    kept = [(i, c) for i, c in sorted(header.items()) if str(c.value).strip() in wanted]
    seen: set[str] = set()
    for _, c in kept:
        label = str(c.value).strip()
        if label in seen:
            raise MaskError(f"`{name}`: 같은 이름의 열 `{label}`이 둘 이상이다")
        seen.add(label)
    rows: list[tuple[int, list[Cell | None]]] = []
    for number, cells in grid[1:]:
        values = [cells.get(i) for i, _ in kept]
        if any(v is not None for v in values):
            rows.append((number, values))
    return Sheet(name, header_row, [c for _, c in kept], rows, len(grid) - 1 - len(rows))


def read_source(path: Path, spec: Mapping[str, dict]) -> tuple[list[Sheet], list[str], bytes | None]:
    """Return the copied sheets in workbook order, every sheet name and the styles part."""
    with zipfile.ZipFile(path) as book:
        shared, parts = ci.book_parts(book)
        styles = book.read(STYLES_PART) if STYLES_PART in book.namelist() else None
        sheets = [
            project(name, read_grid(ET.fromstring(book.read(part)), shared), set(spec[name]["열"]))
            for name, part in parts
            if name in spec
        ]
    return sheets, [name for name, _ in parts], styles


def employee_id(value: object) -> str:
    try:
        return str(ci.parse(value, "글자"))
    except ValueError as err:
        raise MaskError(f"`{ID_COLUMN}`를 읽을 수 없는 칸이 있다") from err


def collect_ids(sheets: Iterable[Sheet]) -> set[str]:
    ids: set[str] = set()
    for sheet in sheets:
        if ID_COLUMN in sheet.names:
            col = sheet.names.index(ID_COLUMN)
            ids.update(employee_id(row[col].value) for _, row in sheet.rows if row[col] is not None)
    return ids


def load_or_create_key(path: Path) -> tuple[bytes, bool]:
    """Read the hex key, or create it with owner-only permissions."""
    if path.exists():
        try:
            key = bytes.fromhex(path.read_text(encoding="ascii").strip())
        except ValueError as err:
            raise MaskError("키 파일을 읽을 수 없다") from err
        if len(key) < KEY_BYTES:
            raise MaskError("키 파일이 너무 짧다")
        return key, False
    path.parent.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    key = secrets.token_bytes(KEY_BYTES)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(key.hex() + "\n")
    return key, True


def assign(ids: Iterable[str], key: bytes) -> dict[str, str]:
    """Number the IDs E001, E002, ... in the order of their keyed hash."""
    ordered = sorted(ids, key=lambda i: hmac.new(key, i.encode("utf-8"), hashlib.sha256).digest())
    width = max(SEQ_MIN_WIDTH, len(str(len(ordered))))
    return {eid: f"{SEQ_PREFIX}{n:0{width}d}" for n, eid in enumerate(ordered, 1)}


def embedded_columns(sheet: Sheet) -> list[int]:
    """Columns other than employee_id whose text holds the row's own employee ID."""
    if ID_COLUMN not in sheet.names:
        return []
    col = sheet.names.index(ID_COLUMN)
    found: list[int] = []
    for i, label in enumerate(sheet.names):
        if i == col:
            continue
        for _, row in sheet.rows:
            eid, cell = row[col], row[i]
            if eid is not None and cell is not None and isinstance(cell.value, str) and employee_id(eid.value) in cell.value:
                found.append(i)
                break
    return found


def pseudonymize(sheets: Sequence[Sheet], mapping: Mapping[str, str]) -> dict[str, list[str]]:
    """Replace IDs in place and return, per sheet, the record ID columns that held one."""
    embedded: dict[str, list[str]] = {}
    for sheet in sheets:
        if ID_COLUMN not in sheet.names:
            continue
        col = sheet.names.index(ID_COLUMN)
        extra = embedded_columns(sheet)
        embedded[sheet.name] = [sheet.names[i] for i in extra]
        for _, row in sheet.rows:
            if row[col] is None:
                continue
            eid = employee_id(row[col].value)
            row[col] = Cell(mapping[eid], row[col].style)
            for i in extra:
                cell = row[i]
                if cell is not None and isinstance(cell.value, str):
                    row[i] = Cell(cell.value.replace(eid, mapping[eid]), cell.style)
    return embedded


def column_letter(index: int) -> str:
    letters = ""
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def cell_xml(ref: str, cell: Cell) -> str:
    style = f' s="{cell.style}"' if cell.style is not None else ""
    if isinstance(cell.value, ci.CellError):
        return f'<c r="{ref}"{style} t="e"><v>{ERROR_TEXT}</v></c>'
    if isinstance(cell.value, float):
        return f'<c r="{ref}"{style}><v>{cell.value!r}</v></c>'
    return f'<c r="{ref}"{style} t="inlineStr"><is><t xml:space="preserve">{escape(str(cell.value))}</t></is></c>'


def sheet_xml(sheet: Sheet) -> str:
    lines = [(sheet.header_row, list(sheet.headers)), *sheet.rows]
    body = []
    for number, cells in lines:
        row = "".join(cell_xml(f"{column_letter(i)}{number}", c) for i, c in enumerate(cells, 1) if c is not None)
        body.append(f'<row r="{number}">{row}</row>')
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{NS_MAIN}"><sheetData>{"".join(body)}</sheetData></worksheet>'


def write_copy(path: Path, sheets: Sequence[Sheet], styles: bytes | None) -> None:
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    overrides = [f'<Override PartName="/xl/workbook.xml" ContentType="{TYPE_BOOK}"/>']
    overrides += [f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{TYPE_SHEET}"/>' for i in range(1, len(sheets) + 1)]
    rels = [f'<Relationship Id="rId{i}" Type="{NS_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1)]
    if styles is not None:
        overrides.append(f'<Override PartName="/{STYLES_PART}" ContentType="{TYPE_STYLES}"/>')
        rels.append(f'<Relationship Id="rId{len(sheets) + 1}" Type="{NS_REL}/styles" Target="styles.xml"/>')
    entries = "".join(f'<sheet name={quoteattr(s.name)} sheetId="{i}" r:id="rId{i}"/>' for i, s in enumerate(sheets, 1))
    parts = {
        "[Content_Types].xml": head + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>' + "".join(overrides) + "</Types>",
        "_rels/.rels": head + f'<Relationships xmlns="{NS_PKG_REL}"><Relationship Id="rId1" '
        f'Type="{NS_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": head + f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}"><sheets>{entries}</sheets></workbook>',
        "xl/_rels/workbook.xml.rels": head + f'<Relationships xmlns="{NS_PKG_REL}">{"".join(rels)}</Relationships>',
    }
    parts.update({f"xl/worksheets/sheet{i}.xml": sheet_xml(s) for i, s in enumerate(sheets, 1)})
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as book:
        for part, text in parts.items():
            book.writestr(part, text)
        if styles is not None:
            book.writestr(STYLES_PART, styles)


def write_mapping(path: Path, mapping: Mapping[str, str]) -> None:
    path.parent.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(MAPPING_HEADER)
        writer.writerows(sorted(((seq, eid) for eid, seq in mapping.items())))


def collect_names(path: Path, every_sheet: Sequence[str]) -> set[str]:
    """Read person names from any name column of the source, in memory only."""
    _, book = ci.read_workbook(path, set(every_sheet))
    names: set[str] = set()
    for headers, records in book.values():
        for header in headers:
            if header.strip().lower() in NAME_HEADERS:
                names.update(str(r[header]).strip() for r in records if isinstance(r.get(header), str) and r[header].strip())
    return names


def canonical(value: object) -> object:
    return ERROR_TEXT if isinstance(value, ci.CellError) else value


def verify(
    source: Path,
    copy: Path,
    source_hash: str,
    sheets: Sequence[Sheet],
    mapping: Mapping[str, str],
    embedded: Mapping[str, list[str]],
    names: set[str],
    spec: Mapping[str, dict],
) -> list[Check]:
    """Check the copy against the source without printing any value."""
    reverse = {seq: eid for eid, seq in mapping.items()}
    kept = [s.name for s in sheets]
    _, src = ci.read_workbook(source, set(kept))
    order, cpy = ci.read_workbook(copy, set(kept))
    differ = left_ids = left_names = extra_cols = 0
    for sheet in sheets:
        headers = sheet.names
        cp_headers, cp_rows = cpy.get(sheet.name, ([], []))
        extra_cols += len([h for h in cp_headers if h not in spec[sheet.name]["열"]])
        src_rows = [r for r in src[sheet.name][1] if any(r.get(h) is not None for h in headers)]
        if cp_headers != headers or len(cp_rows) != len(src_rows):
            differ += max(1, abs(len(cp_rows) - len(src_rows)))
            continue
        for s_row, c_row in zip(src_rows, cp_rows):
            if s_row[ci.ROW] != c_row[ci.ROW]:
                differ += 1
                continue
            seq = c_row.get(ID_COLUMN)
            eid = reverse.get(str(seq)) if seq is not None else None
            for h in headers:
                got, want = c_row.get(h), s_row.get(h)
                if h == ID_COLUMN:
                    same = (got is None and want is None) or (got is not None and want is not None and eid == employee_id(want))
                elif h in embedded.get(sheet.name, []) and isinstance(got, str) and eid is not None:
                    same = got.replace(str(seq), eid) == want
                else:
                    same = canonical(got) == canonical(want)
                differ += not same
                if isinstance(got, str):
                    text = got.strip()
                    left_ids += text in mapping or (h in embedded.get(sheet.name, []) and any(e in got for e in mapping))
                    left_names += text in names
    return [
        Check("원본 그대로", sha256(source) == source_hash, ""),
        Check("대응 1대1", len(set(mapping.values())) == len(mapping) == len(reverse), f"{len(mapping)}명"),
        Check("시트 순서", order == kept, f"{len(kept)}개"),
        Check("되돌리면 원본과 같음", differ == 0, f"다른 칸 {differ}"),
        Check("남은 사번", left_ids == 0, f"{left_ids}건"),
        Check("남은 이름", left_names == 0, f"{left_names}건, 원본 이름 {len(names)}개와 대조"),
        Check("규격 밖 열", extra_cols == 0, f"{extra_cols}개"),
    ]


def report(lines: list[str]) -> None:
    sys.stdout.write("\n".join(lines) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="hr-risk 입력 엑셀의 가명 파일과 대응표를 만든다")
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="가명 파일(.xlsx)")
    parser.add_argument("--mapping", type=Path, required=True, help="대응표(.csv). 순번ID와 사번만 담는다")
    parser.add_argument("--key", type=Path, required=True, help="순번ID 순서를 정하는 키 파일. 없으면 만든다")
    args = parser.parse_args(argv)
    made: list[Path] = []
    checks: list[Check] = []
    try:
        for target in (args.out, args.mapping):
            if target.exists():
                raise MaskError(f"이미 있는 파일은 덮어쓰지 않는다: {target.name}")
        spec = json.loads(ci.SPEC_FILE.read_text(encoding="utf-8"))["시트"]
        source_hash = sha256(args.source)
        sheets, every_sheet, styles = read_source(args.source, spec)
        ids = collect_ids(sheets)
        if not ids:
            raise MaskError(f"`{ID_COLUMN}` 값이 하나도 없다")
        key, key_created = load_or_create_key(args.key)
        mapping = assign(ids, key)
        embedded = pseudonymize(sheets, mapping)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        made.append(args.out)  # both were checked absent above, so a partial file is ours to delete
        write_copy(args.out, sheets, styles)
        made.append(args.mapping)
        write_mapping(args.mapping, mapping)
        checks = verify(args.source, args.out, source_hash, sheets, mapping, embedded, collect_names(args.source, every_sheet), spec)
    except MaskError as err:
        failed = [f"판정: {STOP}", f"이유: {err}"]
    except (OSError, KeyError, IndexError, ValueError, zipfile.BadZipFile, ET.ParseError) as err:
        # The exception text can carry a path or a cell value, so only its type is shown.
        failed = [f"판정: {STOP}", f"이유: 엑셀이나 파일을 처리할 수 없다({type(err).__name__})"]
    else:
        failed = [f"판정: {STOP}", "이유: 검증 실패"] if not all(c.ok for c in checks) else []
    if failed:
        for path in made:
            path.unlink(missing_ok=True)
        if checks:
            failed +=["", "검증", *(f"- {c.name}: {PASS if c.ok else '실패'} ({c.detail})" for c in checks)]
        report(["가명 처리 " + failed[0], *failed[1:], "만든 파일은 지웠다"])
        return EXIT_CODES[STOP]
    lines = [
        f"가명 처리 판정: {PASS}",
        f"가명 파일: {args.out.resolve()}",
        f"대응표: {args.mapping.resolve()}",
        f"키: {'새로 만듦' if key_created else '있던 키를 씀'} ({args.key.resolve()})",
        f"직원: {len(mapping)}명, 옮긴 시트: {len(sheets)}개",
        "",
        "시트",
        *(f"- {s.name}: 행 {len(s.rows)}, 옮긴 열 {len(s.headers)}" + (f", 옮긴 열이 모두 빈 행 {s.dropped}" if s.dropped else "") for s in sheets),
        "",
        "사번을 순번ID로 바꾼 기록 번호 열",
        *([f"- {sheet}: {', '.join(cols)}" for sheet, cols in embedded.items() if cols] or ["- 없음"]),
        "",
        "검증",
        *(f"- {c.name}: {PASS} ({c.detail})" if c.detail else f"- {c.name}: {PASS}" for c in checks),
    ]
    report(lines)
    return EXIT_CODES[PASS]


if __name__ == "__main__":
    raise SystemExit(main())
