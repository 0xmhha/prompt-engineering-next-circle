"""Read .xlsx sheets into lists of dicts with the Python standard library only.

The first row of each sheet is the header. Cell values come back as strings
(numbers and dates keep their raw Excel text), or None for empty cells.
"""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

__all__ = ["read_workbook"]

_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_T_TAG = "{%s}t" % _NS["m"]
_COL_RE = re.compile(r"[A-Z]+")


def _column_index(cell_ref: str) -> int:
    match = _COL_RE.match(cell_ref)
    if match is None:
        raise ValueError(f"bad cell reference: {cell_ref}")
    index = 0
    for ch in match.group():
        index = index * 26 + ord(ch) - ord("A") + 1
    return index - 1


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.iter(_T_TAG)) for si in root.findall("m:si", _NS)]


def _cell_value(cell: ET.Element, shared: list[str]) -> str | None:
    kind = cell.get("t")
    value = cell.find("m:v", _NS)
    if kind == "s" and value is not None and value.text is not None:
        return shared[int(value.text)]
    if kind == "inlineStr":
        return "".join(t.text or "" for t in cell.iter(_T_TAG))
    return value.text if value is not None else None


def read_workbook(path: Path) -> dict[str, list[dict[str, str | None]]]:
    """Return every sheet of the workbook as a list of row dicts keyed by header.

    Raises:
        FileNotFoundError: the file does not exist.
        zipfile.BadZipFile: the file is not an .xlsx workbook.
    """
    with zipfile.ZipFile(path) as archive:
        shared = _shared_strings(archive)
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {rel.get("Id"): rel.get("Target") or "" for rel in rels}
        sheets: dict[str, list[dict[str, str | None]]] = {}
        sheets_el = workbook.find("m:sheets", _NS)
        for sheet in sheets_el if sheets_el is not None else []:
            target = targets[sheet.get("{%s}id" % _NS["r"])].lstrip("/")
            part = target if target.startswith("xl/") else f"xl/{target}"
            data = ET.fromstring(archive.read(part)).find("m:sheetData", _NS)
            rows: list[list[str | None]] = []
            for row in data.findall("m:row", _NS) if data is not None else []:
                cells = {_column_index(c.get("r", "A1")): _cell_value(c, shared) for c in row.findall("m:c", _NS)}
                width = max(cells) + 1 if cells else 0
                rows.append([cells.get(i) for i in range(width)])
            header = [h or "" for h in rows[0]] if rows else []
            sheets[sheet.get("name", "")] = [
                dict(zip(header, r + [None] * (len(header) - len(r)))) for r in rows[1:]
            ]
        return sheets
