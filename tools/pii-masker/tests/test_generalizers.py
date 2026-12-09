from __future__ import annotations

from datetime import date, datetime
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pii_masker.generalizers import (
    generalize_age_band,
    generalize_region,
    generalize_tenure_band,
    mask_name,
)


class TestGeneralizeAgeBand(unittest.TestCase):
    def test_numeric_boundary_ages(self) -> None:
        cases = [
            (20, "<25"),
            (24, "<25"),
            (24.9, "<25"),
            (25, "25-29"),
            (29, "25-29"),
            (30, "30-34"),
            (34, "30-34"),
            (35, "35-39"),
            (39, "35-39"),
            (40, "40-44"),
            (44, "40-44"),
            (45, "45-49"),
            (49, "45-49"),
            (50, "50+"),
            (65, "50+"),
            ("34", "30-34"),
        ]
        for age, expected in cases:
            self.assertEqual(generalize_age_band(age), expected, f"age={age}")

    def test_birth_dates_with_as_of_and_leap_day(self) -> None:
        as_of = date(2026, 4, 30)
        self.assertEqual(generalize_age_band(date(2001, 4, 30), as_of=as_of), "25-29")
        self.assertEqual(generalize_age_band(date(2001, 5, 1), as_of=as_of), "<25")
        self.assertEqual(generalize_age_band("1976-04-30", as_of=as_of), "50+")
        self.assertEqual(generalize_age_band("1976-05-01", as_of=as_of), "45-49")
        self.assertEqual(generalize_age_band(datetime(1996, 4, 30, 8, 30), as_of=as_of), "30-34")

        # Leap-day birthday check
        self.assertEqual(
            generalize_age_band(date(2000, 2, 29), as_of=date(2025, 2, 28)),
            "<25",
        )
        self.assertEqual(
            generalize_age_band(date(2000, 2, 29), as_of=date(2025, 3, 1)),
            "25-29",
        )

    def test_invalid_and_missing_as_of(self) -> None:
        self.assertIsNone(generalize_age_band(None))
        self.assertIsNone(generalize_age_band(True))
        self.assertIsNone(generalize_age_band(-1))
        self.assertIsNone(generalize_age_band(float("nan")))
        self.assertIsNone(generalize_age_band(date(2026, 5, 1), as_of=date(2026, 4, 30)))
        self.assertIsNone(generalize_age_band("not-a-date"))
        with self.assertRaises(ValueError):
            generalize_age_band(date(1990, 1, 1))
        with self.assertRaises(ValueError):
            generalize_age_band("1990-01-01")


class TestGeneralizeRegion(unittest.TestCase):
    def test_korean_provinces_and_metros(self) -> None:
        cases = [
            ("서울특별시", "서울"),
            ("서울시", "서울"),
            ("서울 강남구", "서울"),
            ("서울강남구", "서울"),
            ("경기도", "경기"),
            ("경기 성남시 분당구", "경기"),
            ("경기도 광주시", "경기"),
            ("광주광역시 서구", "광주"),
            ("부산광역시 해운대구", "부산"),
            ("인천광역시 연수구", "인천"),
            ("대구시 수성구", "대구"),
            ("대전 유성구", "대전"),
            ("울산광역시", "울산"),
            ("세종특별자치시", "세종"),
            ("강원특별자치도 춘천시", "강원"),
            ("강원도 원주시", "강원"),
            ("충청북도 청주시", "충북"),
            ("충청남도 천안시", "충남"),
            ("전북특별자치도 전주시", "전북"),
            ("전라북도 전주시", "전북"),
            ("전라남도 순천시", "전남"),
            ("경상북도 포항시", "경북"),
            ("경상남도 창원시", "경남"),
            ("제주특별자치도 제주시", "제주"),
            ("Seoul Gangnam-gu", "서울"),
        ]
        for raw, expected in cases:
            self.assertEqual(generalize_region(raw), expected, f"raw={raw}")

    def test_fallback_first_token_and_empty(self) -> None:
        self.assertEqual(generalize_region("수원시 팔달구"), "수원시")
        self.assertEqual(generalize_region("해외 미국"), "해외")
        self.assertIsNone(generalize_region(None))
        self.assertIsNone(generalize_region(""))
        self.assertIsNone(generalize_region("   "))


class TestGeneralizeTenureBand(unittest.TestCase):
    def test_exact_tenure_band_boundaries(self) -> None:
        cases = [
            (0.0, "<1"),
            (0.999, "<1"),
            (1.0, "1-3"),
            (2.999, "1-3"),
            (3.0, "3-5"),
            (4.999, "3-5"),
            (5.0, "5-8"),
            (7.999, "5-8"),
            (8.0, "8+"),
            (15.2, "8+"),
        ]
        for years, expected in cases:
            self.assertEqual(generalize_tenure_band(years), expected, f"years={years}")

    def test_invalid_tenure_values(self) -> None:
        self.assertIsNone(generalize_tenure_band(None))
        self.assertIsNone(generalize_tenure_band(True))
        self.assertIsNone(generalize_tenure_band(-0.1))
        self.assertIsNone(generalize_tenure_band(float("nan")))
        self.assertIsNone(generalize_tenure_band(float("inf")))


class TestMaskName(unittest.TestCase):
    def test_korean_and_english_names(self) -> None:
        cases = [
            ("홍길동", "홍*동"),
            ("남궁민수", "남**수"),
            ("선우용녀아", "선***아"),
            ("이산", "이*"),
            ("김", "*"),
            ("  박지우  ", "박*우"),
            ("John Doe", "J**n D*e"),
            ("A B", "* *"),
            ("", ""),
            ("   ", ""),
            (None, ""),
        ]
        for raw, expected in cases:
            self.assertEqual(mask_name(raw), expected, f"raw={raw!r}")


if __name__ == "__main__":
    unittest.main()
