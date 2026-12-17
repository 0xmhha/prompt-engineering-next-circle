from __future__ import annotations

from datetime import date, datetime
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pii_masker.classes import ColumnClass
from pii_masker.detectors import (
    HARD_DROP_ALIASES,
    detect_value_kind,
    is_hard_drop_column,
    is_valid_rrn,
    normalize_label,
    scan_text_for_hard_drop,
)


class TestColumnClass(unittest.TestCase):
    def test_enum_values_and_str_compat(self) -> None:
        self.assertEqual(ColumnClass.HARD_DROP, "hard_drop")
        self.assertEqual(ColumnClass.IDENTIFIER, "identifier")
        self.assertEqual(ColumnClass.AUDIT_ONLY, "audit_only")
        self.assertEqual(ColumnClass.AGGREGATE_ONLY, "aggregate_only")
        self.assertEqual(ColumnClass.FEATURE, "feature")
        self.assertEqual(ColumnClass.LABEL, "label")
        self.assertEqual({c.value for c in ColumnClass}, {
            "hard_drop",
            "identifier",
            "audit_only",
            "aggregate_only",
            "feature",
            "label",
        })


class TestNormalizeAndAliases(unittest.TestCase):
    def test_normalize_label_nfkc_case_spaces_underscores_hyphens(self) -> None:
        self.assertEqual(normalize_label("Resident_Registration-No "), "residentregistrationno")
        self.assertEqual(normalize_label("주민 등록-번호"), "주민등록번호")
        self.assertEqual(normalize_label("Ｅ－Ｍａｉｌ＿Address"), "emailaddress")
        self.assertEqual(normalize_label("　휴대　전화_번호 "), "휴대전화번호")

    def test_hard_drop_aliases_cover_required_fields_and_exclude_audit_only(self) -> None:
        for expected in (
            "rrn",
            "주민등록번호",
            "passport",
            "여권번호",
            "driverslicense",
            "운전면허번호",
            "alienregistration",
            "외국인등록번호",
            "phone",
            "휴대전화",
            "전화번호",
            "연락처",
            "email",
            "이메일",
            "address",
            "주소",
        ):
            self.assertIn(expected, HARD_DROP_ALIASES)

        for non_hard_drop in (
            "residencedistrict",
            "residence",
            "거주구",
            "거주지역",
            "employeeid",
            "사번",
            "birthdate",
            "생년월일",
        ):
            self.assertNotIn(non_hard_drop, HARD_DROP_ALIASES)


class TestRrnValidation(unittest.TestCase):
    def test_valid_rrns_1900s_and_2000s(self) -> None:
        self.assertTrue(is_valid_rrn("900101-1234567"))
        self.assertTrue(is_valid_rrn("9001012234567"))
        self.assertTrue(is_valid_rrn("000229-3123456"))  # 2000 is leap year
        self.assertTrue(is_valid_rrn("051231-4123456"))
        self.assertTrue(is_valid_rrn("850715-5123456"))
        self.assertTrue(is_valid_rrn("921103-6123456"))
        self.assertTrue(is_valid_rrn("040229-7123456"))  # 2004 is leap year
        self.assertTrue(is_valid_rrn("100808-8123456"))

    def test_invalid_rrns_dates_and_7th_digit(self) -> None:
        self.assertFalse(is_valid_rrn("000229-1123456"))  # 1900 is NOT leap year
        self.assertFalse(is_valid_rrn("990230-1234567"))  # Feb 30 invalid
        self.assertFalse(is_valid_rrn("991301-1234567"))  # Month 13 invalid
        self.assertFalse(is_valid_rrn("990001-1234567"))  # Month 00 invalid
        self.assertFalse(is_valid_rrn("990100-1234567"))  # Day 00 invalid
        self.assertFalse(is_valid_rrn("990101-0234567"))  # 7th digit 0 invalid
        self.assertFalse(is_valid_rrn("990101-9234567"))  # 7th digit 9 invalid
        self.assertFalse(is_valid_rrn("990101-123456"))   # Too short
        self.assertFalse(is_valid_rrn("990101-12345678")) # Too long
        self.assertFalse(is_valid_rrn("2026-04-30"))


class TestDetectValueKind(unittest.TestCase):
    def test_detects_all_hard_drop_kinds(self) -> None:
        self.assertEqual(detect_value_kind("900101-1234567"), "rrn")
        self.assertEqual(detect_value_kind("900101-5234567"), "alien_registration")
        self.assertEqual(detect_value_kind("M12345678"), "passport")
        self.assertEqual(detect_value_kind("M123A4567"), "passport")
        self.assertEqual(detect_value_kind("11-23-456789-01"), "drivers_license")
        self.assertEqual(detect_value_kind("서울-11-123456-01"), "drivers_license")
        self.assertEqual(detect_value_kind("010-1234-5678"), "phone")
        self.assertEqual(detect_value_kind("01012345678"), "phone")
        self.assertEqual(detect_value_kind("+82-10-1234-5678"), "phone")
        self.assertEqual(detect_value_kind("02-555-1234"), "phone")
        self.assertEqual(detect_value_kind("kim.hr@example.co.kr"), "email")
        self.assertEqual(detect_value_kind("서울특별시 강남구 테헤란로 152"), "address")
        self.assertEqual(detect_value_kind("경기도 성남시 분당구 정자동 178-1 101호"), "address")
        self.assertEqual(detect_value_kind("123 Main Street"), "address")

    def test_ignores_ids_dates_and_region_districts(self) -> None:
        for safe_val in (
            "E0001",
            "EMP-001",
            "100234",
            "2026-04-30",
            "2026/04/30",
            "서울 강남구",
            "경기 성남시",
            "서울특별시",
            "경기도",
            "개발1팀",
            "정기인상",
            "50000000",
            "서울 2호선",
            "서울 1호점",
        ):
            self.assertIsNone(detect_value_kind(safe_val), f"Falsely flagged: {safe_val}")


class TestIsHardDropColumn(unittest.TestCase):
    def test_header_alias_triggers_hard_drop(self) -> None:
        dropped, kind = is_hard_drop_column("주민 등록-번호", [])
        self.assertTrue(dropped)
        self.assertIsNotNone(kind)

        dropped_en, kind_en = is_hard_drop_column("Personal_E-Mail", ["n/a"])
        self.assertTrue(dropped_en)
        self.assertIsNotNone(kind_en)

    def test_value_threshold_overrides_feature_header(self) -> None:
        # 2 of 4 non-empty str cells = 0.5 -> triggers drop even with feature header
        dropped, kind = is_hard_drop_column(
            "base_salary",
            ["900101-1234567", "none", "", None, "910202-2234567", "missing"],
        )
        self.assertTrue(dropped)
        self.assertEqual(kind, "rrn")

        # 1 of 3 non-empty str cells < 0.5 -> not dropped
        dropped_low, kind_low = is_hard_drop_column(
            "notes",
            ["010-1234-5678", "normal note", "another note"],
        )
        self.assertFalse(dropped_low)
        self.assertIsNone(kind_low)

    def test_numeric_boolean_and_date_cells_ignored(self) -> None:
        # Even if an int looks like 13 digits or phone digits, numeric cells are ignored
        dropped, kind = is_hard_drop_column(
            "employee_id",
            [100234, 100235, 9001011234567, True, False, 1012345678],
        )
        self.assertFalse(dropped)
        self.assertIsNone(kind)

        dropped_dates, kind_dates = is_hard_drop_column(
            "hire_date",
            [date(2026, 4, 30), datetime(2026, 4, 30, 9, 0)],
        )
        self.assertFalse(dropped_dates)
        self.assertIsNone(kind_dates)

    def test_residence_district_column_not_dropped(self) -> None:
        dropped, kind = is_hard_drop_column(
            "residence_district",
            ["서울 강남구", "경기 성남시", "부산 해운대구", "서울특별시"],
        )
        self.assertFalse(dropped)
        self.assertIsNone(kind)


class TestScanTextForHardDrop(unittest.TestCase):
    def test_finds_embedded_patterns_and_ignores_safe_html(self) -> None:
        html = (
            "<html><meta charset='utf-8'><body>"
            "<p data-asof='2026-04-30'>직원 E0001 거주지 서울 강남구</p>"
            "<p>주민번호: 900101-1234567 / 연락처: 010-9876-5432 / "
            "메일: alice.park@company.co.kr / 면허: 11-23-456789-01</p>"
            "<p>외국인: 950505-5123456 / 주소: 서울특별시 강남구 테헤란로 152</p>"
            "</body></html>"
        )
        hits = scan_text_for_hard_drop(html)
        kinds = {k for k, _ in hits}
        values = {v for _, v in hits}
        self.assertIn("rrn", kinds)
        self.assertIn("alien_registration", kinds)
        self.assertIn("phone", kinds)
        self.assertIn("email", kinds)
        self.assertIn("drivers_license", kinds)
        self.assertIn("address", kinds)
        self.assertIn("900101-1234567", values)
        self.assertIn("010-9876-5432", values)
        self.assertIn("alice.park@company.co.kr", values)
        self.assertNotIn("2026-04-30", values)
        self.assertNotIn("E0001", values)
        self.assertNotIn("서울 강남구", values)


if __name__ == "__main__":
    unittest.main()
