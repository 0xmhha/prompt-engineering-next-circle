"""Read .xlsx workbooks as plain grids with the Python standard library only.

Unlike a header-plus-rows reader, a grid keeps every cell and every blank row,
because the analyze-hr-attrition-risk backtest sheet stacks tables of different widths separated
by blank rows. This is a small copy of what that skill needs, kept here so the two
skills can be installed and loaded separately.
"""

import re
import zipfile
from pathlib import Path
from typing import Final
from xml.etree import ElementTree as ET

__all__ = ["Grid", "WorkbookError", "read_grids"]

Grid = list[list[str | None]]

_MAIN_NS: Final = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_DOC_REL_NS: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS: Final = {"m": _MAIN_NS}
_REL_ID: Final = f"{{{_DOC_REL_NS}}}id"
_TEXT_TAG: Final = f"{{{_MAIN_NS}}}t"
_CELL_REF: Final = re.compile(r"([A-Z]+)(\d+)")
# Some writers store whole numbers as "123.0"; both must read as "123".
_WHOLE_FLOAT: Final = re.compile(r"(-?\d+)\.0+")
_LETTERS: Final = 26


class WorkbookError(Exception):
    """The file is missing or is not a readable .xlsx workbook."""


def read_grids(path: Path, only: set[str] | None = None) -> dict[str, Grid]:
    """Return every sheet (or only the named ones) as rows of cell text, blank rows kept.

    Rows are numbered as Excel shows them: grid[0] is row 1. Empty cells are None.

    Raises:
        WorkbookError: the file is missing, not a zip archive, or not a workbook.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            shared = _shared_strings(archive)
            return {
                name: _grid(archive.read(target), shared)
                for name, target in _sheet_targets(archive)
                if only is None or name in only
            }
    except FileNotFoundError as err:
        raise WorkbookError(f"Workbook '{path.name}' not found.") from err
    except (zipfile.BadZipFile, KeyError, ET.ParseError, IndexError, ValueError) as err:
        raise WorkbookError(f"'{path.name}' is not a readable .xlsx workbook ({type(err).__name__}).") from err


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    return ["".join(node.text or "" for node in item.iter(_TEXT_TAG)) for item in root.findall("m:si", _NS)]


def _sheet_targets(archive: zipfile.ZipFile) -> list[tuple[str, str]]:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    relations = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    target_by_id = {rel.get("Id"): rel.get("Target", "") for rel in relations}
    sheets = workbook.find("m:sheets", _NS)
    targets: list[tuple[str, str]] = []
    for sheet in sheets if sheets is not None else []:
        target = target_by_id[sheet.get(_REL_ID)].lstrip("/")
        targets.append((sheet.get("name", ""), target if target.startswith("xl/") else f"xl/{target}"))
    return targets


def _grid(xml: bytes, shared: list[str]) -> Grid:
    data = ET.fromstring(xml).find("m:sheetData", _NS)
    cells: dict[int, dict[int, str | None]] = {}
    for row_index, row in enumerate(data if data is not None else [], start=1):
        row_number = int(row.get("r", row_index))
        next_col = 0
        for cell in row:
            match = _CELL_REF.fullmatch(cell.get("r") or "")
            col = _column_index(match.group(1)) if match else next_col
            cells.setdefault(row_number, {})[col] = _cell_text(cell, shared)
            next_col = col + 1
    if not cells:
        return []
    grid: Grid = []
    for number in range(1, max(cells) + 1):
        row_cells = cells.get(number, {})
        grid.append([row_cells.get(c) for c in range(max(row_cells) + 1)] if row_cells else [])
    return grid


def _cell_text(cell: ET.Element, shared: list[str]) -> str | None:
    kind = cell.get("t")
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.iter(_TEXT_TAG))
    value = cell.find("m:v", _NS)
    if value is None or value.text is None or kind == "e":
        return None
    if kind == "s":
        return shared[int(value.text)]
    if kind == "b":
        return "TRUE" if value.text == "1" else "FALSE"
    whole = _WHOLE_FLOAT.fullmatch(value.text)
    return whole.group(1) if whole else value.text


def _column_index(letters: str) -> int:
    index = 0
    for letter in letters:
        index = index * _LETTERS + (ord(letter) - ord("A") + 1)
    return index - 1
