"""Minimal .xlsx reading and writing with the Python standard library.

Reading returns each sheet as a list of dicts keyed by header. Writing produces
a workbook with plain text and number cells and no styling, which Excel and
LibreOffice open as-is.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

__all__ = ["Cell", "WorkbookError", "WorkbookReader", "write_workbook"]

Cell = str | int | float | None

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_M = f"{{{_NS_MAIN}}}"
_R = f"{{{_NS_REL}}}"
_COLUMN_LETTERS = re.compile(r"[A-Z]+")
_ALPHABET = 26
MAX_SHEET_NAME = 31  # Excel's limit on sheet name length


class WorkbookError(Exception):
    """The workbook cannot be opened, or a sheet or column is missing."""


def column_index(cell_ref: str) -> int:
    """Return the zero-based column of a cell reference such as ``AB12``."""
    match = _COLUMN_LETTERS.match(cell_ref)
    if match is None:
        raise WorkbookError(f"unreadable cell reference {cell_ref!r}")
    index = 0
    for letter in match.group(0):
        index = index * _ALPHABET + ord(letter) - ord("A") + 1
    return index - 1


def column_letters(index: int) -> str:
    """Return the column letters for a zero-based column index."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, _ALPHABET)
        letters = chr(ord("A") + rest) + letters
    return letters


class WorkbookReader:
    """Read-only access to the sheets of an .xlsx file. Use as a context manager."""

    def __init__(self, path: Path) -> None:
        try:
            self._zip = zipfile.ZipFile(path)
        except (FileNotFoundError, IsADirectoryError, zipfile.BadZipFile) as err:
            raise WorkbookError(f"cannot open {path}: {err}") from err
        self._shared = self._read_shared_strings()
        self._targets = self._read_sheet_targets()

    def __enter__(self) -> WorkbookReader:
        return self

    def __exit__(self, *_: object) -> None:
        self._zip.close()

    def has_sheet(self, sheet: str) -> bool:
        return sheet in self._targets

    def _read_shared_strings(self) -> list[str]:
        name = "xl/sharedStrings.xml"
        if name not in self._zip.namelist():
            return []
        root = ElementTree.fromstring(self._zip.read(name))
        return ["".join(t.text or "" for t in si.iter(f"{_M}t")) for si in root.findall(f"{_M}si")]

    def _read_sheet_targets(self) -> dict[str, str]:
        try:
            rels = ElementTree.fromstring(self._zip.read("xl/_rels/workbook.xml.rels"))
            workbook = ElementTree.fromstring(self._zip.read("xl/workbook.xml"))
        except KeyError as err:
            raise WorkbookError(f"not a spreadsheet workbook: {err}") from err
        rel_targets = {rel.get("Id"): rel.get("Target", "") for rel in rels}
        sheets = workbook.find(f"{_M}sheets")
        targets: dict[str, str] = {}
        for sheet in sheets if sheets is not None else []:
            target = rel_targets.get(sheet.get(f"{_R}id"), "").lstrip("/")
            targets[sheet.get("name", "")] = target if target.startswith("xl/") else f"xl/{target}"
        return targets

    def _cell_text(self, cell: ElementTree.Element) -> str:
        cell_type = cell.get("t")
        if cell_type == "inlineStr":
            return "".join(t.text or "" for t in cell.iter(f"{_M}t"))
        value = cell.find(f"{_M}v")
        if value is None or value.text is None:
            return ""
        if cell_type == "s":
            return self._shared[int(value.text)]
        return value.text

    def rows(self, sheet: str, columns: Sequence[str]) -> list[dict[str, str]]:
        """Return the rows of ``sheet`` restricted to ``columns``, all as stripped text.

        Raises:
            WorkbookError: the sheet or one of the columns is missing.
        """
        target = self._targets.get(sheet)
        if target is None:
            raise WorkbookError(f"sheet {sheet!r} not found")
        grid: list[list[str]] = []
        for row in ElementTree.fromstring(self._zip.read(target)).iter(f"{_M}row"):
            cells = {column_index(c.get("r", "")): self._cell_text(c) for c in row.findall(f"{_M}c")}
            grid.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
        if not grid:
            raise WorkbookError(f"sheet {sheet!r} is empty")
        header = grid[0]
        missing = [c for c in columns if c not in header]
        if missing:
            raise WorkbookError(f"sheet {sheet!r} is missing columns {missing}")
        positions = {c: header.index(c) for c in columns}
        return [
            {c: (row[i] if i < len(row) else "").strip() for c, i in positions.items()}
            for row in grid[1:]
            if any(row)
        ]


def _cell_xml(ref: str, value: Cell) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        value = str(value)
    if isinstance(value, int | float):
        return f'<c r="{ref}"><v>{value}</v></c>'
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'


def _sheet_xml(rows: Sequence[Sequence[Cell]]) -> str:
    body = "".join(
        f'<row r="{r + 1}">'
        + "".join(_cell_xml(f"{column_letters(c)}{r + 1}", v) for c, v in enumerate(row))
        + "</row>"
        for r, row in enumerate(rows)
    )
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{_NS_MAIN}"><sheetData>{body}</sheetData></worksheet>'


def write_workbook(path: Path, sheets: Mapping[str, Sequence[Sequence[Cell]]]) -> None:
    """Write ``sheets`` (name → rows) to ``path`` as an .xlsx file.

    Raises:
        ValueError: a sheet name is empty or longer than Excel allows.
    """
    names = list(sheets)
    for name in names:
        if not name or len(name) > MAX_SHEET_NAME:
            raise ValueError(f"invalid sheet name {name!r}")
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(len(names))
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f"{overrides}</Types>"
    )
    root_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_NS_PKG_REL}">'
        '<Relationship Id="rId1" Target="xl/workbook.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
        "</Relationships>"
    )
    sheet_entries = "".join(
        f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names)
    )
    workbook = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{_NS_MAIN}" xmlns:r="{_NS_REL}">'
        f"<sheets>{sheet_entries}</sheets></workbook>"
    )
    workbook_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{_NS_PKG_REL}">'
        + "".join(
            f'<Relationship Id="rId{i + 1}" Target="worksheets/sheet{i + 1}.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
            for i in range(len(names))
        )
        + "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for i, name in enumerate(names):
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", _sheet_xml(sheets[name]))
