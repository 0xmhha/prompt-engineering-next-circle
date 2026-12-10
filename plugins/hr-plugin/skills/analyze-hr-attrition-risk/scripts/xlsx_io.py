"""Read and write .xlsx workbooks with the Python standard library only.

Reading returns every sheet as a header row plus data rows of cell text, so the
caller decides how to parse numbers and dates. Writing produces a minimal
workbook that Excel and LibreOffice open.
"""

from __future__ import annotations

import os
import re
import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

__all__ = ["Cell", "CellValue", "Sheet", "WorkbookError", "iter_cells", "read_workbook", "write_workbook"]

Cell = str | None
CellValue = str | int | float | None

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_DOC_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS = {"m": _MAIN_NS}
_REL_ID = f"{{{_DOC_REL_NS}}}id"
_TEXT_TAG = f"{{{_MAIN_NS}}}t"
_CELL_REF = re.compile(r"([A-Z]+)(\d+)")
# Excel stores whole numbers such as employee numbers as "2101234" but some
# writers emit "2101234.0"; both must read as the same text.
_WHOLE_FLOAT = re.compile(r"(-?\d+)\.0+")
# Characters that XML 1.0 does not allow; they would make the file unreadable.
_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
# Excel's own limit on sheet names, and the characters it refuses in them.
_MAX_SHEET_NAME = 31
_BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
_LETTERS = 26


class WorkbookError(Exception):
    """The file is not a readable .xlsx workbook."""


@dataclass(frozen=True, slots=True)
class Sheet:
    """One worksheet: the first row as the header, the rest as data rows.

    Every data row has exactly as many cells as the header. Empty cells are None.
    """

    name: str
    header: tuple[str, ...]
    rows: tuple[tuple[Cell, ...], ...]


def read_workbook(path: Path) -> dict[str, Sheet]:
    """Read every sheet of an .xlsx file, keyed by sheet name.

    Raises:
        WorkbookError: the file is missing, not a zip archive, or not a workbook.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            shared = _shared_strings(archive)
            return {
                name: _read_sheet(name, archive.read(target), shared)
                for name, target in _sheet_targets(archive)
            }
    except FileNotFoundError as err:
        raise WorkbookError(f"Workbook '{path}' not found.") from err
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as err:
        raise WorkbookError(f"'{path.name}' is not a readable .xlsx workbook ({type(err).__name__}).") from err


def iter_cells(path: Path) -> Iterator[tuple[str, str, str]]:
    """Yield (sheet name, cell reference such as 'C14', text) for every non-empty cell.

    Unlike read_workbook, row numbers are the ones Excel shows, blank rows included.

    Raises:
        WorkbookError: the file is missing, not a zip archive, or not a workbook.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            shared = _shared_strings(archive)
            sheets = [(name, ET.fromstring(archive.read(target))) for name, target in _sheet_targets(archive)]
    except FileNotFoundError as err:
        raise WorkbookError(f"Workbook '{path}' not found.") from err
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as err:
        raise WorkbookError(f"'{path.name}' is not a readable .xlsx workbook ({type(err).__name__}).") from err
    for name, root in sheets:
        data = root.find("m:sheetData", _NS)
        if data is None:
            continue
        for row_index, row in enumerate(data, start=1):
            row_number = int(row.get("r", row_index))
            for col_index, cell in enumerate(row):
                reference = cell.get("r") or f"{_column_letters(col_index)}{row_number}"
                text = _cell_text(cell, shared)
                if text:
                    yield name, reference, text


def write_workbook(path: Path, sheets: Sequence[tuple[str, Sequence[Sequence[CellValue]]]]) -> None:
    """Write sheets to an .xlsx file. Each sheet is (name, rows); the first row is the header.

    The file is written to a temporary name and then moved into place, so a
    failed write never leaves a half-written workbook behind.

    Raises:
        ValueError: a sheet name is empty, too long, repeated, or has a character Excel refuses.
    """
    names = [name for name, _ in sheets]
    for name in names:
        _check_sheet_name(name)
    if len(set(names)) != len(names):
        raise ValueError("Sheet names must be unique.")

    parts: dict[str, str] = {
        "[Content_Types].xml": _content_types(len(sheets)),
        "_rels/.rels": _ROOT_RELS,
        "xl/workbook.xml": _workbook_xml(names),
        "xl/_rels/workbook.xml.rels": _workbook_rels(len(sheets)),
        "xl/styles.xml": _STYLES,
    }
    for index, (_, rows) in enumerate(sheets, start=1):
        parts[f"xl/worksheets/sheet{index}.xml"] = _sheet_xml(rows)

    temporary = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for part_name, xml in parts.items():
            archive.writestr(part_name, xml)
    os.replace(temporary, path)


# --- reading ---------------------------------------------------------------


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    return ["".join(node.text or "" for node in item.iter(_TEXT_TAG)) for item in root.findall("m:si", _NS)]


def _sheet_targets(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    relations = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    target_by_id = {rel.get("Id"): rel.get("Target", "") for rel in relations}
    sheets_node = workbook.find("m:sheets", _NS)
    if sheets_node is None:
        return []
    targets: list[tuple[str, str]] = []
    for sheet in sheets_node:
        target = target_by_id[sheet.get(_REL_ID)].lstrip("/")
        targets.append((sheet.get("name", ""), target if target.startswith("xl/") else f"xl/{target}"))
    return targets


def _read_sheet(name: str, xml: bytes, shared: list[str]) -> Sheet:
    data = ET.fromstring(xml).find("m:sheetData", _NS)
    raw_rows = [_read_row(row, shared) for row in data] if data is not None else []
    if not raw_rows:
        return Sheet(name=name, header=(), rows=())
    header = tuple((cell or "").strip() for cell in raw_rows[0])
    width = len(header)
    rows = tuple(
        tuple((row + [None] * width)[:width])
        for row in raw_rows[1:]
        if any(cell not in (None, "") for cell in row)
    )
    return Sheet(name=name, header=header, rows=rows)


def _read_row(row: ET.Element, shared: list[str]) -> list[Cell]:
    cells: dict[int, Cell] = {}
    next_index = 0
    for cell in row:
        reference = cell.get("r")
        match = _CELL_REF.fullmatch(reference) if reference else None
        index = _column_index(match.group(1)) if match else next_index
        cells[index] = _cell_text(cell, shared)
        next_index = index + 1
    if not cells:
        return []
    return [cells.get(i) for i in range(max(cells) + 1)]


def _cell_text(cell: ET.Element, shared: list[str]) -> Cell:
    kind = cell.get("t")
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(_TEXT_TAG))
    value = cell.find("m:v", _NS)
    if value is None or value.text is None:
        return None
    text = value.text
    if kind == "s":
        return shared[int(text)]
    if kind == "b":
        return "TRUE" if text == "1" else "FALSE"
    if kind == "e":
        return None
    whole = _WHOLE_FLOAT.fullmatch(text)
    return whole.group(1) if whole else text


def _column_index(letters: str) -> int:
    index = 0
    for letter in letters:
        index = index * _LETTERS + (ord(letter) - ord("A") + 1)
    return index - 1


# --- writing ---------------------------------------------------------------


def _check_sheet_name(name: str) -> None:
    if not name or len(name) > _MAX_SHEET_NAME or _BAD_SHEET_CHARS.search(name):
        raise ValueError(f"Invalid sheet name: '{name}'.")


def _column_letters(index: int) -> str:
    letters = ""
    number = index + 1
    while number:
        number, remainder = divmod(number - 1, _LETTERS)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _cell_xml(reference: str, value: CellValue) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        value = "TRUE" if value else "FALSE"
    if isinstance(value, int | float) and value == value and abs(value) != float("inf"):
        return f'<c r="{reference}"><v>{value}</v></c>'
    text = escape(_ILLEGAL_XML.sub("", str(value)))
    return f'<c r="{reference}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _sheet_xml(rows: Sequence[Sequence[CellValue]]) -> str:
    lines = []
    for row_number, row in enumerate(rows, start=1):
        cells = "".join(
            _cell_xml(f"{_column_letters(col)}{row_number}", value) for col, value in enumerate(row)
        )
        lines.append(f'<row r="{row_number}">{cells}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{_MAIN_NS}"><sheetData>{"".join(lines)}</sheetData></worksheet>'
    )


def _workbook_xml(names: Sequence[str]) -> str:
    sheets = "".join(
        f'<sheet name="{escape(name, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>'
        for i, name in enumerate(names, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{_MAIN_NS}" xmlns:r="{_DOC_REL_NS}"><sheets>{sheets}</sheets></workbook>'
    )


def _workbook_rels(count: int) -> str:
    sheet_type = f"{_DOC_REL_NS}/worksheet"
    rels = "".join(
        f'<Relationship Id="rId{i}" Type="{sheet_type}" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, count + 1)
    )
    styles = f'<Relationship Id="rId{count + 1}" Type="{_DOC_REL_NS}/styles" Target="styles.xml"/>'
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{rels}{styles}</Relationships>"
    )


def _content_types(count: int) -> str:
    sheet_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
    sheets = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{sheet_type}"/>'
        for i in range(1, count + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f"{sheets}</Types>"
    )


_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="xl/workbook.xml"/></Relationships>'
)

_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<styleSheet xmlns="{_MAIN_NS}">'
    '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)
