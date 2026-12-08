"""TDD tests for secure, stdlib-only .xlsx reader and inspector."""

from __future__ import annotations

import datetime
import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

ENGINE_DIR = Path(__file__).resolve().parent.parent / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def build_synthetic_xlsx(
    sheets: list[dict],
    *,
    date1904: bool = False,
    shared_strings: list[str] | None = None,
    styles_xml: str | None = None,
    extra_files: dict[str, bytes | str] | None = None,
) -> bytes:
    """Build a minimal synthetic .xlsx byte buffer for unit tests."""
    buf = io.BytesIO()
    ct_parts = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
    ]
    sheet_elems: list[str] = []
    wb_rels: list[str] = []
    files: dict[str, bytes | str] = {}

    for idx, sh in enumerate(sheets, start=1):
        rid = f"rId{idx}"
        state_attr = f' state="{sh["state"]}"' if sh.get("state") else ""
        sheet_elems.append(
            f'<sheet name="{sh["name"]}" sheetId="{idx}"{state_attr} r:id="{rid}"/>'
        )
        wb_rels.append(
            f'<Relationship Id="{rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
        ct_parts.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        files[f"xl/worksheets/sheet{idx}.xml"] = sh["xml"]
        if sh.get("rels_xml"):
            files[f"xl/worksheets/_rels/sheet{idx}.xml.rels"] = sh["rels_xml"]

    next_rid = len(sheets) + 1
    if shared_strings is not None:
        wb_rels.append(
            f'<Relationship Id="rId{next_rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
            'Target="sharedStrings.xml"/>'
        )
        next_rid += 1
        si_xml = "".join(
            s if s.startswith("<si>") else f"<si><t>{s}</t></si>" for s in shared_strings
        )
        files["xl/sharedStrings.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"{si_xml}</sst>"
        )

    if styles_xml is not None:
        wb_rels.append(
            f'<Relationship Id="rId{next_rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
        files["xl/styles.xml"] = styles_xml

    files["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + "".join(ct_parts)
        + "</Types>"
    )
    files["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    d1904 = "1" if date1904 else "0"
    files["xl/workbook.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<workbookPr date1904="{d1904}"/>'
        "<sheets>" + "".join(sheet_elems) + "</sheets>"
        "</workbook>"
    )
    files["xl/_rels/workbook.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(wb_rels)
        + "</Relationships>"
    )
    if extra_files:
        files.update(extra_files)

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data.encode("utf-8") if isinstance(data, str) else data)
    return buf.getvalue()


class TestXlsxReader(unittest.TestCase):
    """Tests for xlsx.py security, parsing, date conversion, and inspect."""

    def test_sanitize_header_strips_controls_and_truncates_64(self) -> None:
        from hr_insight.xlsx import sanitize_header

        raw = "  \x00\x1b[31memployee_\nid\r\t\u202e" + ("X" * 80)
        cleaned = sanitize_header(raw)
        self.assertEqual(len(cleaned), 64)
        self.assertNotIn("\x00", cleaned)
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("\r", cleaned)
        self.assertNotIn("\t", cleaned)
        self.assertNotIn("\u202e", cleaned)
        self.assertTrue(cleaned.startswith("[31memployee_idXXXX"))

    def test_excel_serial_to_date_1900_and_1904(self) -> None:
        from hr_insight.xlsx import XlsxFormatError, excel_serial_to_date

        self.assertEqual(excel_serial_to_date(1, date1904=False), datetime.date(1900, 1, 1))
        self.assertEqual(excel_serial_to_date(59, date1904=False), datetime.date(1900, 2, 28))
        self.assertEqual(excel_serial_to_date(61, date1904=False), datetime.date(1900, 3, 1))
        self.assertEqual(excel_serial_to_date(46142, date1904=False), datetime.date(2026, 4, 30))

        self.assertEqual(excel_serial_to_date(0, date1904=True), datetime.date(1904, 1, 1))
        self.assertEqual(excel_serial_to_date(44680, date1904=True), datetime.date(2026, 4, 30))

        with self.assertRaises(XlsxFormatError):
            excel_serial_to_date(-1, date1904=False)
        with self.assertRaises(XlsxFormatError):
            excel_serial_to_date(float("nan"), date1904=False)

    def test_rejects_doctype_before_et_fromstring(self) -> None:
        from hr_insight.xlsx import XlsxSecurityError, inspect_workbook, read_workbook

        xxe_sheet = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<!DOCTYPE worksheet [<!ENTITY xxe "boom">]>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData/>"
            "</worksheet>"
        )
        raw_xlsx = build_synthetic_xlsx([{"name": "Sheet1", "xml": xxe_sheet}])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "xxe.xlsx"
            p.write_bytes(raw_xlsx)
            with mock.patch("hr_insight.xlsx.ET.fromstring", side_effect=ET.fromstring) as spy:
                with self.assertRaises(XlsxSecurityError):
                    read_workbook(p)
                for call in spy.call_args_list:
                    arg = call.args[0]
                    text = arg.decode("utf-8", errors="ignore") if isinstance(arg, bytes) else str(arg)
                    self.assertNotIn("doctype", text.lower())
            with self.assertRaises(XlsxSecurityError):
                inspect_workbook(p)

        # Also reject <!doctype inside an unused xml part such as docProps/core.xml
        clean_sheet = (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData/></worksheet>"
        )
        raw_unused = build_synthetic_xlsx(
            [{"name": "Sheet1", "xml": clean_sheet}],
            extra_files={"docProps/core.xml": "<!doctype core><core/>"},
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "xxe_unused.xlsx"
            p.write_bytes(raw_unused)
            with self.assertRaises(XlsxSecurityError):
                read_workbook(p)

        # Also reject UTF-16 <!DOCTYPE before ET.fromstring
        utf16_xxe = (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<!DOCTYPE worksheet>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData/></worksheet>"
        ).encode("utf-16-le")
        raw_utf16 = build_synthetic_xlsx(
            [{"name": "Sheet1", "xml": clean_sheet}],
            extra_files={"xl/worksheets/sheet1.xml": b"\xff\xfe" + utf16_xxe},
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "xxe_utf16.xlsx"
            p.write_bytes(raw_utf16)
            with self.assertRaises(XlsxSecurityError):
                read_workbook(p)

    def test_rejects_zip_bomb_size_and_compression_ratio(self) -> None:
        from hr_insight.xlsx import XlsxSecurityError, read_workbook

        big_comment = "A" * 50000
        sheet_xml = (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData><!-- {big_comment} --></sheetData>"
            "</worksheet>"
        )
        raw = build_synthetic_xlsx([{"name": "Sheet1", "xml": sheet_xml}])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bomb.xlsx"
            p.write_bytes(raw)
            # Ratio limit exceeded (highly compressible repeated 'A's -> > 100x)
            with self.assertRaises(XlsxSecurityError):
                read_workbook(p, max_compression_ratio=100.0)
            # Total uncompressed byte limit exceeded
            with self.assertRaises(XlsxSecurityError):
                read_workbook(p, max_uncompressed_bytes=4096, max_compression_ratio=10000.0)

    def test_reads_types_sparse_cells_and_1900_1904_dates(self) -> None:
        from hr_insight.xlsx import read_workbook

        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<numFmts count="1">'
            '<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>'
            "</numFmts>"
            '<cellXfs count="4">'
            '<xf numFmtId="0"/>'
            '<xf numFmtId="14"/>'
            '<xf numFmtId="164"/>'
            '<xf numFmtId="1"/>'
            "</cellXfs>"
            "</styleSheet>"
        )
        shared_strings = [
            "employee_id",
            "<si><r><t>hire_</t></r><r><t>date</t></r><rPh><t>ignored</t></rPh></si>",
            "E001",
        ]
        sheet_xml = (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData>"
            '<row r="1">'
            '<c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="s"><v>1</v></c>'
            '<c r="C1" t="inlineStr"><is><t>review_date</t></is></c>'
            '<c r="D1" t="inlineStr"><is><t>active</t></is></c>'
            '<c r="E1" t="inlineStr"><is><t>salary</t></is></c>'
            "</row>"
            '<row r="2">'
            '<c r="A2" t="s"><v>2</v></c>'
            '<c r="B2" s="1"><v>46142</v></c>'
            '<c r="C2" s="2"><v>46142</v></c>'
            '<c r="D2" t="b"><v>1</v></c>'
            '<c r="E2" s="3"><v>6500</v></c>'
            "</row>"
            '<row r="3">'
            '<c r="A3" t="str"><v>E002</v></c>'
            '<c r="C3" t="d"><v>2026-04-15</v></c>'
            '<c r="E3"><v>7200.5</v></c>'
            "</row>"
            "</sheetData>"
            "</worksheet>"
        )
        raw_1900 = build_synthetic_xlsx(
            [{"name": "v_employees_current", "xml": sheet_xml}],
            date1904=False,
            shared_strings=shared_strings,
            styles_xml=styles_xml,
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dates1900.xlsx"
            p.write_bytes(raw_1900)
            wb = read_workbook(p)
            self.assertFalse(wb.date1904)
            sh = wb.sheets["v_employees_current"]
            self.assertEqual(sh.headers, ("employee_id", "hire_date", "review_date", "active", "salary"))
            self.assertEqual(sh.row_count, 2)
            self.assertEqual(sh.rows[0], ("E001", datetime.date(2026, 4, 30), datetime.date(2026, 4, 30), True, 6500))
            self.assertEqual(sh.rows[1], ("E002", None, datetime.date(2026, 4, 15), None, 7200.5))

        # Now 1904 system (serial 44680 -> 2026-04-30)
        sheet_1904 = sheet_xml.replace(">46142<", ">44680<")
        raw_1904 = build_synthetic_xlsx(
            [{"name": "v_employees_current", "xml": sheet_1904}],
            date1904=True,
            shared_strings=shared_strings,
            styles_xml=styles_xml,
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "dates1904.xlsx"
            p.write_bytes(raw_1904)
            wb = read_workbook(p)
            self.assertTrue(wb.date1904)
            sh = wb.sheets["v_employees_current"]
            self.assertEqual(sh.rows[0][1], datetime.date(2026, 4, 30))
            self.assertEqual(sh.rows[0][2], datetime.date(2026, 4, 30))

    def test_excludes_and_reports_hidden_sheets_comments_and_never_emits_cell_values(self) -> None:
        from hr_insight.xlsx import inspect_workbook, read_workbook

        visible_sheet = (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData>"
            '<row r="1">'
            '<c r="A1" t="inlineStr"><is><t>employee_id</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>col_with_\n\t\x7f\u202ectrl_' + ("Z" * 70) + "</t></is></c>"
            "</row>"
            '<row r="2">'
            '<c r="A2" t="inlineStr"><is><t>SENSITIVE_CELL_VALUE_123</t></is></c>'
            '<c r="B2" t="inlineStr"><is><t>ANOTHER_SECRET_999</t></is></c>'
            "</row>"
            "</sheetData>"
            "</worksheet>"
        )
        hidden_sheet = (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData>"
            '<row r="1"><c r="A1" t="inlineStr"><is><t>HIDDEN_HDR</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>HIDDEN_VAL</t></is></c></row>'
            "</sheetData>"
            "</worksheet>"
        )
        comments_rel_target = ".." + "/comments1.xml"
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rIdC1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="{comments_rel_target}"/>'
            "</Relationships>"
        )
        comments_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<commentList>"
            '<comment ref="A2"><text><t>COMMENT_SECRET_ALPHA</t></text></comment>'
            '<comment ref="B2"><text><t>COMMENT_SECRET_BETA</t></text></comment>'
            "</commentList>"
            "</comments>"
        )
        raw = build_synthetic_xlsx(
            [
                {"name": "VisibleSheet", "xml": visible_sheet, "rels_xml": rels_xml},
                {"name": "SecretHidden", "state": "hidden", "xml": hidden_sheet},
                {"name": "VeryHiddenOne", "state": "veryHidden", "xml": hidden_sheet},
            ],
            extra_files={"xl/comments1.xml": comments_xml},
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "hidden_comments.xlsx"
            p.write_bytes(raw)

            wb = read_workbook(p)
            self.assertEqual(list(wb.sheets.keys()), ["VisibleSheet"])
            self.assertEqual(len(wb.hidden_sheets), 2)
            self.assertEqual(
                {h["name"]: h["state"] for h in wb.hidden_sheets},
                {"SecretHidden": "hidden", "VeryHiddenOne": "veryHidden"},
            )
            self.assertEqual(wb.total_comments, 2)
            self.assertEqual(wb.comment_counts.get("VisibleSheet"), 2)

            report = inspect_workbook(p)
            serialized = json.dumps(report, ensure_ascii=False)
            self.assertNotIn("SENSITIVE_CELL_VALUE_123", serialized)
            self.assertNotIn("ANOTHER_SECRET_999", serialized)
            self.assertNotIn("HIDDEN_HDR", serialized)
            self.assertNotIn("HIDDEN_VAL", serialized)
            self.assertNotIn("COMMENT_SECRET_ALPHA", serialized)
            self.assertNotIn("COMMENT_SECRET_BETA", serialized)
            self.assertEqual(len(report["sheets"]), 1)
            self.assertEqual(report["sheets"][0]["name"], "VisibleSheet")
            self.assertEqual(report["sheets"][0]["row_count"], 1)
            self.assertEqual(len(report["sheets"][0]["columns"][1]), 64)
            for ctrl in ("\n", "\t", "\x7f", "\u202e"):
                self.assertNotIn(ctrl, report["sheets"][0]["columns"][1])
            self.assertTrue(report["sheets"][0]["columns"][1].startswith("col_with_ctrl_Z"))
            self.assertEqual(report["total_comments"], 2)
            self.assertEqual(len(report["hidden_sheets"]), 2)


if __name__ == "__main__":
    unittest.main()
