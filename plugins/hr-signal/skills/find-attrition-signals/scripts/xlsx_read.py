"""Read an .xlsx workbook with the standard library only.

load(path) -> {sheet name: [ {header: value, ...}, ... ]}, every value a string ("" when the cell is empty).
The first row of each sheet is the header. Dates stay as the workbook stores them (Excel serial numbers or text);
callers convert them with to_date().
"""

import datetime as dt
import re
import xml.etree.ElementTree as ET
import zipfile

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group()
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def load(path):
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_NS + "si"):
                shared.append("".join(t.text or "" for t in si.iter(_NS + "t")))
        book = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        out = {}
        for sheet in book.iter(_NS + "sheet"):
            part = target[sheet.get(_REL)].lstrip("/")
            part = part if part.startswith("xl/") else "xl/" + part
            rows = []
            for row in ET.fromstring(z.read(part)).iter(_NS + "row"):
                cells = {}
                for c in row.findall(_NS + "c"):
                    kind, v = c.get("t"), c.find(_NS + "v")
                    if kind == "s" and v is not None:
                        val = shared[int(v.text)]
                    elif kind == "inlineStr":
                        val = "".join(t.text or "" for t in c.iter(_NS + "t"))
                    else:
                        val = v.text if v is not None and v.text is not None else ""
                    cells[_col_index(c.get("r"))] = val.strip()
                rows.append(cells)
            if not rows:
                out[sheet.get("name")] = []
                continue
            header = rows[0]
            cols = [(i, header[i]) for i in sorted(header) if header[i]]
            out[sheet.get("name")] = [{h: r.get(i, "") for i, h in cols} for r in rows[1:] if any(r.values())]
        return out


def columns(rows_or_header):
    """Header names of a sheet given its rows (empty sheet -> [])."""
    return list(rows_or_header[0].keys()) if rows_or_header else []


def to_date(value):
    """Excel serial number or ISO text -> date; None for an empty or unreadable value."""
    s = str(value).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}([ T].*)?", s):
        try:
            return dt.date.fromisoformat(s[:10])
        except ValueError:
            return None
    try:
        n = float(s)
    except ValueError:
        return None
    if not 1 <= n <= 109574:  # 1900-01-01 .. 2199-12-31
        return None
    return dt.date(1899, 12, 30) + dt.timedelta(days=int(n))


def to_number(value):
    s = str(value).strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None
