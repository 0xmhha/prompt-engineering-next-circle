"""Secure, Python standard-library-only .xlsx workbook reader and inspector."""

from __future__ import annotations

import datetime
import math
import posixpath
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

DEFAULT_MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
DEFAULT_MAX_COMPRESSION_RATIO = 100.0

_BUILTIN_DATE_NUMFMT_IDS = frozenset(
    {14, 15, 16, 17, 22, 27, 28, 29, 30, 31, 36, 50, 51, 52, 53, 54, 55, 56, 57, 58}
)
_CELL_REF_RE = re.compile(r"^([A-Za-z]+)\d+$")
_DATE_FMT_TOKEN_RE = re.compile(
    r"(?:y{2,4}|d{1,2}\s*[/\-.,년월일]|[/\-.,년월일]\s*d{1,2}|m{1,2}\s*[/\-.]\s*d{1,2})"
)
_QUOTED_TEXT_RE = re.compile(r'"[^"]*"')
_BRACKET_TAG_RE = re.compile(r"\[[^\]]*\]")
_ESCAPED_CHAR_RE = re.compile(r"\\.")


class XlsxSecurityError(ValueError):
    """Raised when an .xlsx archive violates security checks (XXE, zip bomb, path escape)."""


class XlsxFormatError(ValueError):
    """Raised when an .xlsx archive is malformed or contains invalid workbook data."""


@dataclass(frozen=True)
class SheetData:
    """Parsed visible worksheet containing sanitized headers and typed rows."""

    name: str
    raw_name: str
    headers: tuple[str, ...]
    raw_headers: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    row_count: int
    comment_count: int

    def as_dicts(self) -> list[dict[str, Any]]:
        """Return rows as dictionaries keyed by sanitized header name."""
        return [dict(zip(self.headers, row)) for row in self.rows]


@dataclass(frozen=True)
class WorkbookData:
    """Parsed workbook metadata, visible sheets, hidden sheet info, and comment counts."""

    path: str
    date1904: bool
    sheets: dict[str, SheetData]
    hidden_sheets: tuple[dict[str, str], ...]
    comment_counts: dict[str, int]
    total_comments: int


def sanitize_header(raw: str, max_len: int = 64) -> str:
    """Strip control/format characters, trim edges, and truncate header to max_len."""
    if raw is None:
        return ""
    cleaned = "".join(
        ch for ch in str(raw) if unicodedata.category(ch) not in ("Cc", "Cf")
    )
    cleaned = cleaned.strip()
    if max_len >= 0:
        cleaned = cleaned[:max_len]
    return cleaned


def excel_serial_to_date(serial: float | int, date1904: bool = False) -> datetime.date:
    """Convert an Excel numeric date serial (1900 or 1904 system) to datetime.date."""
    if isinstance(serial, bool) or not isinstance(serial, (int, float)):
        raise XlsxFormatError(f"Invalid Excel date serial type: {type(serial).__name__}")
    if not math.isfinite(serial) or serial < 0:
        raise XlsxFormatError(f"Invalid Excel date serial value: {serial!r}")

    days = int(math.floor(serial))
    if date1904:
        return datetime.date(1904, 1, 1) + datetime.timedelta(days=days)

    if days < 60:
        if days == 0:
            return datetime.date(1899, 12, 30)
        return datetime.date(1899, 12, 31) + datetime.timedelta(days=days)
    return datetime.date(1899, 12, 30) + datetime.timedelta(days=days)


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _attr_by_local(attrib: dict[str, str], local: str, default: str = "") -> str:
    if local in attrib:
        return attrib[local]
    suffix = f"}}{local}"
    for key, val in attrib.items():
        if key.endswith(suffix):
            return val
    return default


def _col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _resolve_zip_target(base_file: str, target: str) -> str:
    cleaned = target.replace("\\", "/").strip()
    if cleaned.startswith("/"):
        joined = cleaned.lstrip("/")
    else:
        base_dir = posixpath.dirname(base_file)
        joined = posixpath.join(base_dir, cleaned) if base_dir else cleaned
    normalized = posixpath.normpath(joined)
    parts = PurePosixPath(normalized).parts
    if not normalized or normalized == "." or ".." in parts or normalized.startswith("/"):
        raise XlsxSecurityError(f"Unsafe archive relationship target: {target!r}")
    return normalized


def _check_xml_safety(raw_bytes: bytes, member_name: str) -> None:
    lower_bytes = raw_bytes.lower()
    if b"<!doctype" in lower_bytes or b"<!entity" in lower_bytes:
        raise XlsxSecurityError(f"XML DOCTYPE/ENTITY rejected in {member_name}")

    decoded = ""
    if raw_bytes.startswith(b"\xff\xfe"):
        decoded = raw_bytes.decode("utf-16-le", errors="ignore")
    elif raw_bytes.startswith(b"\xfe\xff"):
        decoded = raw_bytes.decode("utf-16-be", errors="ignore")
    elif b"\x00" in raw_bytes[:256]:
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                decoded = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
    if decoded:
        low_text = decoded.lower()
        if "<!doctype" in low_text or "<!entity" in low_text:
            raise XlsxSecurityError(f"Encoded XML DOCTYPE/ENTITY rejected in {member_name}")


def _parse_xml_bytes(raw_bytes: bytes, member_name: str) -> ET.Element:
    _check_xml_safety(raw_bytes, member_name)
    try:
        return ET.fromstring(raw_bytes)
    except ET.ParseError as exc:
        raise XlsxFormatError(f"Malformed XML in {member_name}: {exc}") from exc


def _is_date_format_code(format_code: str) -> bool:
    stripped = _QUOTED_TEXT_RE.sub("", format_code)
    stripped = _BRACKET_TAG_RE.sub("", stripped)
    stripped = _ESCAPED_CHAR_RE.sub("", stripped)
    low = stripped.strip().lower()
    if not low or low in ("general", "standard", "@"):
        return False
    return bool(_DATE_FMT_TOKEN_RE.search(low))


def _read_member_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    remaining_budget: int,
    max_compression_ratio: float,
) -> bytes:
    max_member_allowed = remaining_budget
    if info.compress_size > 0:
        ratio_cap = int(math.floor(info.compress_size * max_compression_ratio))
        if ratio_cap < max_member_allowed:
            max_member_allowed = max(ratio_cap, 0)

    chunks: list[bytes] = []
    total_read = 0
    with zf.open(info, "r") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > remaining_budget:
                raise XlsxSecurityError(
                    f"Archive uncompressed size exceeded limit while reading {info.filename}"
                )
            if info.compress_size > 0 and (total_read / info.compress_size) > max_compression_ratio:
                raise XlsxSecurityError(
                    f"Compression ratio exceeded {max_compression_ratio} for {info.filename}"
                )
            if info.compress_size == 0 and total_read > 0:
                raise XlsxSecurityError(
                    f"Non-empty member {info.filename} has zero compressed size"
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _load_archive_xml_members(
    path: Path,
    *,
    max_uncompressed_bytes: int,
    max_compression_ratio: float,
) -> dict[str, bytes]:
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Workbook file not found: {path}")

    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            total_declared = 0
            for info in infos:
                if info.file_size < 0 or info.compress_size < 0:
                    raise XlsxSecurityError(f"Invalid zip sizes for {info.filename}")
                total_declared += info.file_size
                if total_declared > max_uncompressed_bytes:
                    raise XlsxSecurityError(
                        f"Archive uncompressed size {total_declared} exceeds {max_uncompressed_bytes}"
                    )
                if info.file_size > 0:
                    if info.compress_size == 0:
                        raise XlsxSecurityError(
                            f"Zip member {info.filename} has zero compressed size"
                        )
                    ratio = info.file_size / info.compress_size
                    if ratio > max_compression_ratio:
                        raise XlsxSecurityError(
                            f"Zip member {info.filename} ratio {ratio:.1f} exceeds {max_compression_ratio}"
                        )

            members: dict[str, bytes] = {}
            remaining = max_uncompressed_bytes
            for info in infos:
                if info.is_dir():
                    continue
                low_name = info.filename.lower()
                if not (low_name.endswith(".xml") or low_name.endswith(".rels")):
                    continue
                data = _read_member_bounded(
                    zf,
                    info,
                    remaining_budget=remaining,
                    max_compression_ratio=max_compression_ratio,
                )
                remaining -= len(data)
                _check_xml_safety(data, info.filename)
                members[info.filename] = data
            return members
    except zipfile.BadZipFile as exc:
        raise XlsxFormatError(f"Invalid .xlsx zip archive: {path}") from exc


def _parse_relationships(xml_bytes: bytes, member_name: str) -> dict[str, tuple[str, str]]:
    root = _parse_xml_bytes(xml_bytes, member_name)
    rels: dict[str, tuple[str, str]] = {}
    for elem in root:
        if _local_name(elem.tag) != "Relationship":
            continue
        rid = elem.attrib.get("Id", "")
        rtype = elem.attrib.get("Type", "")
        target = elem.attrib.get("Target", "")
        if rid and target:
            rels[rid] = (rtype, target)
    return rels


def _extract_si_text(si_elem: ET.Element) -> str:
    parts: list[str] = []
    for child in si_elem:
        lname = _local_name(child.tag)
        if lname == "t":
            if child.text:
                parts.append(child.text)
        elif lname == "r":
            for rchild in child:
                if _local_name(rchild.tag) == "t" and rchild.text:
                    parts.append(rchild.text)
    return "".join(parts)


def _parse_shared_strings(xml_bytes: bytes, member_name: str) -> list[str]:
    root = _parse_xml_bytes(xml_bytes, member_name)
    strings: list[str] = []
    for child in root:
        if _local_name(child.tag) == "si":
            strings.append(_extract_si_text(child))
    return strings


def _parse_date_style_indices(xml_bytes: bytes, member_name: str) -> set[int]:
    root = _parse_xml_bytes(xml_bytes, member_name)
    custom_date_ids: set[int] = set()
    explicit_non_date_ids: set[int] = set()

    for elem in root:
        if _local_name(elem.tag) == "numFmts":
            for nf in elem:
                if _local_name(nf.tag) != "numFmt":
                    continue
                id_str = nf.attrib.get("numFmtId", "")
                code = nf.attrib.get("formatCode", "")
                try:
                    nf_id = int(id_str)
                except ValueError:
                    continue
                if _is_date_format_code(code):
                    custom_date_ids.add(nf_id)
                else:
                    explicit_non_date_ids.add(nf_id)

    date_fmt_ids = (_BUILTIN_DATE_NUMFMT_IDS - explicit_non_date_ids) | custom_date_ids
    date_styles: set[int] = set()
    for elem in root:
        if _local_name(elem.tag) == "cellXfs":
            for idx, xf in enumerate(elem):
                if _local_name(xf.tag) != "xf":
                    continue
                id_str = xf.attrib.get("numFmtId", "")
                try:
                    nf_id = int(id_str)
                except ValueError:
                    continue
                if nf_id in date_fmt_ids:
                    date_styles.add(idx)
    return date_styles


def _count_comments_in_xml(xml_bytes: bytes, member_name: str) -> int:
    root = _parse_xml_bytes(xml_bytes, member_name)
    count = 0
    for elem in root.iter():
        lname = _local_name(elem.tag)
        if lname in ("comment", "threadedComment"):
            count += 1
    return count


def _parse_number(raw: str) -> int | float:
    text = raw.strip()
    if "." not in text and "e" not in text.lower():
        try:
            return int(text)
        except ValueError:
            pass
    try:
        return float(text)
    except ValueError as exc:
        raise XlsxFormatError("Invalid numeric cell value") from exc


def _parse_cell_value(
    cell: ET.Element,
    *,
    shared_strings: list[str],
    date_styles: set[int],
    date1904: bool,
) -> Any:
    ctype = cell.attrib.get("t", "")
    style_idx: int | None = None
    if "s" in cell.attrib:
        try:
            style_idx = int(cell.attrib["s"])
        except ValueError:
            style_idx = None

    if ctype == "inlineStr":
        for child in cell:
            if _local_name(child.tag) == "is":
                return _extract_si_text(child)
        return ""

    v_text: str | None = None
    for child in cell:
        if _local_name(child.tag) == "v":
            v_text = child.text if child.text is not None else ""
            break

    if v_text is None or v_text == "":
        return None

    if ctype == "s":
        try:
            idx = int(v_text.strip())
            return shared_strings[idx]
        except (ValueError, IndexError) as exc:
            raise XlsxFormatError("Invalid sharedString cell index") from exc

    if ctype == "str":
        return v_text

    if ctype == "b":
        return v_text.strip() in ("1", "true", "TRUE")

    if ctype == "d":
        try:
            return datetime.date.fromisoformat(v_text.strip()[:10])
        except ValueError as exc:
            raise XlsxFormatError("Invalid ISO date cell value") from exc

    if ctype == "e":
        return None

    # Numeric or default cell
    num_val = _parse_number(v_text)
    if style_idx is not None and style_idx in date_styles:
        return excel_serial_to_date(num_val, date1904=date1904)
    return num_val


def _parse_sheet_rows(
    xml_bytes: bytes,
    member_name: str,
    *,
    shared_strings: list[str],
    date_styles: set[int],
    date1904: bool,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[tuple[Any, ...], ...]]:
    root = _parse_xml_bytes(xml_bytes, member_name)
    sheet_data_elem: ET.Element | None = None
    for child in root:
        if _local_name(child.tag) == "sheetData":
            sheet_data_elem = child
            break

    if sheet_data_elem is None:
        return (), (), ()

    raw_rows: list[list[Any]] = []
    for row_elem in sheet_data_elem:
        if _local_name(row_elem.tag) != "row":
            continue
        row_cells: dict[int, Any] = {}
        seq_idx = 0
        for cell in row_elem:
            if _local_name(cell.tag) != "c":
                continue
            ref = cell.attrib.get("r", "")
            match = _CELL_REF_RE.match(ref) if ref else None
            if match:
                col_idx = _col_letters_to_index(match.group(1))
            else:
                col_idx = seq_idx
            seq_idx = col_idx + 1
            val = _parse_cell_value(
                cell,
                shared_strings=shared_strings,
                date_styles=date_styles,
                date1904=date1904,
            )
            row_cells[col_idx] = val

        if not row_cells:
            continue
        max_col = max(row_cells.keys())
        row_list = [row_cells.get(i) for i in range(max_col + 1)]
        if any(v is not None and v != "" for v in row_list):
            raw_rows.append(row_list)

    if not raw_rows:
        return (), (), ()

    header_row = raw_rows[0]
    # Trim trailing blank header cells where data is also blank
    last_non_empty = -1
    for i, val in enumerate(header_row):
        if val is not None and str(val).strip() != "":
            last_non_empty = i
    if last_non_empty < 0:
        return (), (), ()

    width = last_non_empty + 1
    raw_headers = tuple("" if header_row[i] is None else str(header_row[i]) for i in range(width))
    sanitized_headers = tuple(sanitize_header(h) for h in raw_headers)

    data_rows: list[tuple[Any, ...]] = []
    for r in raw_rows[1:]:
        padded = tuple(r[i] if i < len(r) else None for i in range(width))
        if any(v is not None and v != "" for v in padded):
            data_rows.append(padded)

    return sanitized_headers, raw_headers, tuple(data_rows)


def _cell_has_non_empty_payload(cell: ET.Element) -> bool:
    ctype = cell.attrib.get("t", "")
    if ctype == "e":
        return False
    if ctype == "inlineStr":
        for child in cell:
            if _local_name(child.tag) == "is":
                return _extract_si_text(child) != ""
        return False
    for child in cell:
        if _local_name(child.tag) == "v":
            return child.text is not None and child.text != ""
    return False


def _inspect_sheet_schema(
    xml_bytes: bytes,
    member_name: str,
    *,
    shared_strings: list[str],
    date_styles: set[int],
    date1904: bool,
) -> tuple[tuple[str, ...], int]:
    """Read ONLY the header row and count non-empty data rows without reading data cell values."""
    root = _parse_xml_bytes(xml_bytes, member_name)
    sheet_data_elem: ET.Element | None = None
    for child in root:
        if _local_name(child.tag) == "sheetData":
            sheet_data_elem = child
            break
    if sheet_data_elem is None:
        return (), 0

    header_cells: dict[int, Any] | None = None
    header_width = 0
    row_count = 0

    for row_elem in sheet_data_elem:
        if _local_name(row_elem.tag) != "row":
            continue
        if header_cells is None:
            parsed: dict[int, Any] = {}
            seq_idx = 0
            for cell in row_elem:
                if _local_name(cell.tag) != "c":
                    continue
                ref = cell.attrib.get("r", "")
                match = _CELL_REF_RE.match(ref) if ref else None
                col_idx = _col_letters_to_index(match.group(1)) if match else seq_idx
                seq_idx = col_idx + 1
                val = _parse_cell_value(
                    cell,
                    shared_strings=shared_strings,
                    date_styles=date_styles,
                    date1904=date1904,
                )
                parsed[col_idx] = val
            last_non_empty = max(
                (i for i, v in parsed.items() if v is not None and str(v).strip() != ""),
                default=-1,
            )
            if last_non_empty >= 0:
                header_cells = parsed
                header_width = last_non_empty + 1
            continue

        # Data row: only check column indices within header width for non-empty payload
        seq_idx = 0
        has_data = False
        for cell in row_elem:
            if _local_name(cell.tag) != "c":
                continue
            ref = cell.attrib.get("r", "")
            match = _CELL_REF_RE.match(ref) if ref else None
            col_idx = _col_letters_to_index(match.group(1)) if match else seq_idx
            seq_idx = col_idx + 1
            if col_idx < header_width and _cell_has_non_empty_payload(cell):
                has_data = True
                break
        if has_data:
            row_count += 1

    if not header_cells or header_width <= 0:
        return (), 0
    headers = tuple(
        sanitize_header("" if header_cells.get(i) is None else str(header_cells.get(i)))
        for i in range(header_width)
    )
    return headers, row_count


def _parse_workbook_bundle(
    path: str | Path,
    *,
    max_uncompressed_bytes: int,
    max_compression_ratio: float,
    headers_only: bool,
) -> WorkbookData:
    wb_path = Path(path)
    members = _load_archive_xml_members(
        wb_path,
        max_uncompressed_bytes=max_uncompressed_bytes,
        max_compression_ratio=max_compression_ratio,
    )

    workbook_xml_path = "xl/workbook.xml"
    if "_rels/.rels" in members:
        root_rels = _parse_relationships(members["_rels/.rels"], "_rels/.rels")
        for rtype, target in root_rels.values():
            if rtype.endswith("/officeDocument"):
                workbook_xml_path = _resolve_zip_target("", target)
                break

    if workbook_xml_path not in members:
        raise XlsxFormatError(f"Missing workbook XML part: {workbook_xml_path}")

    wb_root = _parse_xml_bytes(members[workbook_xml_path], workbook_xml_path)
    wb_dir = posixpath.dirname(workbook_xml_path)
    wb_base = posixpath.basename(workbook_xml_path)
    wb_rels_path = posixpath.join(wb_dir, "_rels", f"{wb_base}.rels") if wb_dir else f"_rels/{wb_base}.rels"
    wb_rels = (
        _parse_relationships(members[wb_rels_path], wb_rels_path)
        if wb_rels_path in members
        else {}
    )

    date1904 = False
    for elem in wb_root:
        if _local_name(elem.tag) == "workbookPr":
            val = elem.attrib.get("date1904", "0").strip().lower()
            date1904 = val in ("1", "true")
            break

    shared_strings: list[str] = []
    date_styles: set[int] = set()
    for rtype, target in wb_rels.values():
        resolved = _resolve_zip_target(workbook_xml_path, target)
        if rtype.endswith("/sharedStrings") and resolved in members:
            shared_strings = _parse_shared_strings(members[resolved], resolved)
        elif rtype.endswith("/styles") and resolved in members:
            date_styles = _parse_date_style_indices(members[resolved], resolved)

    if not shared_strings and "xl/sharedStrings.xml" in members:
        shared_strings = _parse_shared_strings(
            members["xl/sharedStrings.xml"], "xl/sharedStrings.xml"
        )
    if not date_styles and "xl/styles.xml" in members:
        date_styles = _parse_date_style_indices(members["xl/styles.xml"], "xl/styles.xml")

    sheets_elem: ET.Element | None = None
    for elem in wb_root:
        if _local_name(elem.tag) == "sheets":
            sheets_elem = elem
            break
    if sheets_elem is None:
        raise XlsxFormatError("Missing <sheets> element in workbook.xml")

    visible_sheets: dict[str, SheetData] = {}
    hidden_sheets: list[dict[str, str]] = []
    comment_counts: dict[str, int] = {}
    counted_comment_files: set[str] = set()

    for sheet_elem in sheets_elem:
        if _local_name(sheet_elem.tag) != "sheet":
            continue
        raw_name = sheet_elem.attrib.get("name", "")
        sanitized_name = sanitize_header(raw_name)
        state = sheet_elem.attrib.get("state", "visible")
        rid = _attr_by_local(sheet_elem.attrib, "id", "")

        sheet_target: str | None = None
        if rid and rid in wb_rels:
            _, target = wb_rels[rid]
            sheet_target = _resolve_zip_target(workbook_xml_path, target)

        sheet_comment_count = 0
        if sheet_target:
            s_dir = posixpath.dirname(sheet_target)
            s_base = posixpath.basename(sheet_target)
            s_rels_path = posixpath.join(s_dir, "_rels", f"{s_base}.rels") if s_dir else f"_rels/{s_base}.rels"
            if s_rels_path in members:
                s_rels = _parse_relationships(members[s_rels_path], s_rels_path)
                for rtype, target in s_rels.values():
                    if rtype.endswith("/comments") or rtype.endswith("/threadedComments"):
                        c_path = _resolve_zip_target(sheet_target, target)
                        if c_path in members and c_path not in counted_comment_files:
                            counted_comment_files.add(c_path)
                            sheet_comment_count += _count_comments_in_xml(members[c_path], c_path)

        if sheet_comment_count > 0:
            comment_counts[sanitized_name] = sheet_comment_count

        if state in ("hidden", "veryHidden"):
            hidden_sheets.append({"name": sanitized_name, "state": state})
            continue

        if not sheet_target or sheet_target not in members:
            raise XlsxFormatError(
                f"Worksheet target missing for visible sheet {sanitized_name!r}"
            )

        if headers_only:
            headers, row_count = _inspect_sheet_schema(
                members[sheet_target],
                sheet_target,
                shared_strings=shared_strings,
                date_styles=date_styles,
                date1904=date1904,
            )
            visible_sheets[sanitized_name] = SheetData(
                name=sanitized_name,
                raw_name=raw_name,
                headers=headers,
                raw_headers=headers,
                rows=(),
                row_count=row_count,
                comment_count=sheet_comment_count,
            )
        else:
            headers, raw_headers, rows = _parse_sheet_rows(
                members[sheet_target],
                sheet_target,
                shared_strings=shared_strings,
                date_styles=date_styles,
                date1904=date1904,
            )
            visible_sheets[sanitized_name] = SheetData(
                name=sanitized_name,
                raw_name=raw_name,
                headers=headers,
                raw_headers=raw_headers,
                rows=rows,
                row_count=len(rows),
                comment_count=sheet_comment_count,
            )

    unlinked_comments = 0
    for m_name, m_bytes in sorted(members.items()):
        low = m_name.lower()
        if (low.startswith("xl/comments") or low.startswith("xl/threadedcomments/")) and low.endswith(".xml"):
            if m_name not in counted_comment_files:
                counted_comment_files.add(m_name)
                unlinked_comments += _count_comments_in_xml(m_bytes, m_name)
    if unlinked_comments > 0:
        comment_counts["_unlinked"] = unlinked_comments

    total_comments = sum(comment_counts.values())
    return WorkbookData(
        path=str(wb_path),
        date1904=date1904,
        sheets=visible_sheets,
        hidden_sheets=tuple(hidden_sheets),
        comment_counts=comment_counts,
        total_comments=total_comments,
    )


def read_workbook(
    path: str | Path,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_compression_ratio: float = DEFAULT_MAX_COMPRESSION_RATIO,
) -> WorkbookData:
    """Safely read an .xlsx workbook into typed sheets, excluding hidden sheets and comments."""
    return _parse_workbook_bundle(
        path,
        max_uncompressed_bytes=max_uncompressed_bytes,
        max_compression_ratio=max_compression_ratio,
        headers_only=False,
    )


def inspect_workbook(path: str | Path) -> dict[str, Any]:
    """Inspect an .xlsx workbook and return schema/count metadata with zero cell values."""
    wb = _parse_workbook_bundle(
        path,
        max_uncompressed_bytes=DEFAULT_MAX_UNCOMPRESSED_BYTES,
        max_compression_ratio=DEFAULT_MAX_COMPRESSION_RATIO,
        headers_only=True,
    )
    return {
        "file": Path(wb.path).name,
        "date1904": wb.date1904,
        "sheets": [
            {
                "name": sheet.name,
                "columns": list(sheet.headers),
                "row_count": sheet.row_count,
            }
            for sheet in wb.sheets.values()
        ],
        "hidden_sheets": list(wb.hidden_sheets),
        "comment_counts": dict(wb.comment_counts),
        "total_comments": wb.total_comments,
    }
