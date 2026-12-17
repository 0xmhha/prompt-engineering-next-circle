from __future__ import annotations

from datetime import date, datetime
import math
import unicodedata


_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d")

_REGION_PREFIX_RULES: tuple[tuple[str, str], ...] = (
    ("서울특별시", "서울"),
    ("서울시", "서울"),
    ("서울", "서울"),
    ("부산광역시", "부산"),
    ("부산직할시", "부산"),
    ("부산시", "부산"),
    ("부산", "부산"),
    ("대구광역시", "대구"),
    ("대구직할시", "대구"),
    ("대구시", "대구"),
    ("대구", "대구"),
    ("인천광역시", "인천"),
    ("인천직할시", "인천"),
    ("인천시", "인천"),
    ("인천", "인천"),
    ("광주광역시", "광주"),
    ("광주직할시", "광주"),
    ("광주시", "광주"),
    ("광주", "광주"),
    ("대전광역시", "대전"),
    ("대전직할시", "대전"),
    ("대전시", "대전"),
    ("대전", "대전"),
    ("울산광역시", "울산"),
    ("울산시", "울산"),
    ("울산", "울산"),
    ("세종특별자치시", "세종"),
    ("세종시", "세종"),
    ("세종", "세종"),
    ("경기도", "경기"),
    ("경기", "경기"),
    ("강원특별자치도", "강원"),
    ("강원도", "강원"),
    ("강원", "강원"),
    ("충청북도", "충북"),
    ("충북", "충북"),
    ("충청남도", "충남"),
    ("충남", "충남"),
    ("전북특별자치도", "전북"),
    ("전라북도", "전북"),
    ("전북", "전북"),
    ("전라남도", "전남"),
    ("전남", "전남"),
    ("경상북도", "경북"),
    ("경북", "경북"),
    ("경상남도", "경남"),
    ("경남", "경남"),
    ("제주특별자치도", "제주"),
    ("제주도", "제주"),
    ("제주시", "제주"),
    ("제주", "제주"),
)

_EN_REGION_MAP: dict[str, str] = {
    "seoul": "서울",
    "busan": "부산",
    "daegu": "대구",
    "incheon": "인천",
    "gwangju": "광주",
    "daejeon": "대전",
    "ulsan": "울산",
    "sejong": "세종",
    "gyeonggi": "경기",
    "gyeonggi-do": "경기",
    "gangwon": "강원",
    "gangwon-do": "강원",
    "chungbuk": "충북",
    "chungcheongbuk-do": "충북",
    "chungnam": "충남",
    "chungcheongnam-do": "충남",
    "jeonbuk": "전북",
    "jeollabuk-do": "전북",
    "jeonnam": "전남",
    "jeollanam-do": "전남",
    "gyeongbuk": "경북",
    "gyeongsangbuk-do": "경북",
    "gyeongnam": "경남",
    "gyeongsangnam-do": "경남",
    "jeju": "제주",
    "jeju-do": "제주",
}


def _age_to_band(age: float) -> str | None:
    if not math.isfinite(age) or age < 0:
        return None
    if age < 25:
        return "<25"
    if age < 30:
        return "25-29"
    if age < 35:
        return "30-34"
    if age < 40:
        return "35-39"
    if age < 45:
        return "40-44"
    if age < 50:
        return "45-49"
    return "50+"


def _parse_birth_date(raw: str) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def generalize_age_band(
    value: int | float | date | str | None,
    as_of: date | None = None,
) -> str | None:
    """Convert an age or birth date to a canonical age band."""
    if value is None or isinstance(value, bool):
        return None

    dob: date | None = None
    if isinstance(value, datetime):
        dob = value.date()
    elif isinstance(value, date):
        dob = value
    elif isinstance(value, (int, float)):
        return _age_to_band(float(value))
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return _age_to_band(float(text))
        except ValueError:
            dob = _parse_birth_date(text)
            if dob is None:
                return None
    else:
        return None

    if as_of is None:
        raise ValueError("as_of date is required when generalizing a birth date")
    ref = as_of.date() if isinstance(as_of, datetime) else as_of
    if dob > ref:
        return None
    age = ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))
    return _age_to_band(float(age))


def generalize_region(value: str | None) -> str | None:
    """Normalize a Korean province/metro string to its region level, falling back to first token."""
    if value is None or not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value).strip()
    if not text:
        return None

    first = text.split()[0]
    first_lower = first.lower().rstrip(",")
    if first_lower in _EN_REGION_MAP:
        return _EN_REGION_MAP[first_lower]

    for prefix, canonical in _REGION_PREFIX_RULES:
        if first.startswith(prefix):
            return canonical
    return first


def generalize_tenure_band(tenure_years: float | None) -> str | None:
    """Convert tenure in years to the 01-requirements.md section 6 tenure bands."""
    if tenure_years is None or isinstance(tenure_years, bool):
        return None
    years = float(tenure_years)
    if not math.isfinite(years) or years < 0:
        return None
    if years < 1.0:
        return "<1"
    if years < 3.0:
        return "1-3"
    if years < 5.0:
        return "3-5"
    if years < 8.0:
        return "5-8"
    return "8+"


def _mask_name_token(token: str) -> str:
    n = len(token)
    if n <= 1:
        return "*"
    if n == 2:
        return token[0] + "*"
    return token[0] + ("*" * (n - 2)) + token[-1]


def mask_name(value: str | None) -> str:
    """Mask the middle character(s) of a personal name (e.g. '홍길동' -> '홍*동')."""
    if value is None or not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).strip()
    if not text:
        return ""
    return " ".join(_mask_name_token(tok) for tok in text.split())
