from __future__ import annotations

from collections import Counter
from datetime import date, datetime
import re
from typing import Any, Sequence
import unicodedata


_SEPARATOR_RE = re.compile(r"[\s_\-]+")


def normalize_label(s: str) -> str:
    """Normalize a column header via NFKC, lowercasing, and stripping spaces/underscores/hyphens."""
    normalized = unicodedata.normalize("NFKC", s).lower()
    return _SEPARATOR_RE.sub("", normalized)


_RAW_ALIASES_BY_KIND: dict[str, tuple[str, ...]] = {
    "rrn": (
        "rrn",
        "resident_registration",
        "resident_registration_no",
        "resident_registration_number",
        "resident_reg_no",
        "resident_number",
        "national_id",
        "jumin",
        "jumin_no",
        "주민등록번호",
        "주민번호",
    ),
    "passport": (
        "passport",
        "passport_no",
        "passport_number",
        "여권",
        "여권번호",
    ),
    "drivers_license": (
        "drivers_license",
        "driver's_license",
        "driver_license",
        "drivers_license_no",
        "driver's_license_no",
        "drivers_license_number",
        "driver's_license_number",
        "drivers_licence",
        "driver's_licence",
        "driver_licence",
        "driving_license",
        "driving_licence",
        "운전면허",
        "운전면허번호",
        "면허번호",
    ),
    "alien_registration": (
        "alien_registration",
        "alien_registration_no",
        "alien_registration_number",
        "alien_reg_no",
        "arc",
        "외국인등록번호",
        "외국인번호",
    ),
    "phone": (
        "phone",
        "phone_no",
        "phone_number",
        "mobile",
        "mobile_no",
        "mobile_number",
        "mobile_phone",
        "cell",
        "cell_phone",
        "telephone",
        "tel",
        "contact",
        "contact_number",
        "emergency_contact",
        "전화",
        "전화번호",
        "휴대전화",
        "휴대전화번호",
        "휴대폰",
        "휴대폰번호",
        "핸드폰",
        "핸드폰번호",
        "연락처",
        "비상연락처",
    ),
    "email": (
        "email",
        "e-mail",
        "email_address",
        "personal_email",
        "personal_e-mail",
        "work_email",
        "company_email",
        "mail",
        "이메일",
        "이메일주소",
        "메일주소",
        "전자우편",
    ),
    "address": (
        "address",
        "home_address",
        "street_address",
        "mailing_address",
        "residential_address",
        "full_address",
        "주소",
        "자택주소",
        "현주소",
        "거주지주소",
        "집주소",
        "상세주소",
        "도로명주소",
        "지번주소",
    ),
}

_ALIAS_TO_KIND: dict[str, str] = {
    normalize_label(alias): kind
    for kind, aliases in _RAW_ALIASES_BY_KIND.items()
    for alias in aliases
}

HARD_DROP_ALIASES: frozenset[str] = frozenset(_ALIAS_TO_KIND)

_RRN_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})-?([1-8])\d{6}$")
_PASSPORT_RE = re.compile(
    r"^(?:[MSRGDmsrgd]\d{8}|[MSRGDmsrgd]\d{3}[A-Za-z]\d{4}|[A-Za-z]{2}\d{7})$"
)
_DRIVERS_LICENSE_RE = re.compile(
    r"^(?:(?:1[1-9]|2[0-8])-\d{2}-\d{6}-\d{2}|"
    r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
    r"-?\d{2}-?\d{6}-?\d{2})$"
)
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_PHONE_RE = re.compile(
    r"^(?:"
    r"01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}"
    r"|0(?:2|[3-6][1-5]|70|80)[-.\s]\d{3,4}[-.\s]\d{4}"
    r"|0(?:2\d{7,8}|(?:[3-6][1-5]|70|80)\d{7,8})"
    r"|\+\d{1,3}[-.\s]?\d{1,4}[-.\s]?\d{3,4}[-.\s]?\d{4}"
    r")$"
)

# Detailed street / lot / unit addresses only; region/district strings (e.g. "서울 강남구") must NOT match.
_KO_ADMIN_ADDRESS_RE = re.compile(
    r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주|[가-힣]+(?:시|도|구|군))"
    r".*?(?:(?:대로|번?길|로)\s*\d+(?:-\d+)?|\d+(?:-\d+)?\s*(?:번지|호)(?![가-힣])|[가-힣0-9]+(?:동|읍|면|리)\s+\d+(?:-\d+)?|\d+동\s*\d+호(?![가-힣]))"
)
_KO_ROAD_ADDRESS_RE = re.compile(
    r"(?:[가-힣]{2,}(?:대로|번길|로\d+길)\s*\d+(?:-\d+)?|^[가-힣]{2,}로\s*\d+(?:-\d+)?(?:\s*(?:\(|,|\d+(?:층|호)(?![가-힣])).*)?$|\d+동\s*\d+호(?![가-힣]))"
)
_EN_ADDRESS_RE = re.compile(
    r"^(?:\d{1,6}\s+[A-Za-z0-9.\-\s]+?\b(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Ln|Lane|Dr|Drive|Way|Ct|Court|Pl|Place)\b\.?(?:[\s,].*)?"
    r"|\d{1,5}\s+[A-Za-z\-]+-(?:ro|gil|daero)\b.*)$",
    re.IGNORECASE,
)

# Inline patterns for scanning HTML/free text without flagging dates, IDs, or district names.
_SCAN_SPECS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("rrn_or_alien", re.compile(r"(?<![0-9A-Za-z])(\d{6}-?[1-8]\d{6})(?![0-9A-Za-z])")),
    ("email", re.compile(r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})(?![A-Za-z0-9._%+\-])")),
    (
        "drivers_license",
        re.compile(
            r"(?<![0-9A-Za-z])((?:(?:1[1-9]|2[0-8])|(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주))"
            r"-\d{2}-\d{6}-\d{2})(?![0-9A-Za-z])"
        ),
    ),
    (
        "phone",
        re.compile(
            r"(?<![0-9A-Za-z+])("
            r"\+\d{1,3}[-.\s]?\d{1,4}[-.\s]?\d{3,4}[-.\s]?\d{4}"
            r"|01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}"
            r"|0(?:2|[3-6][1-5]|70|80)[-.\s]\d{3,4}[-.\s]\d{4}"
            r")(?![0-9A-Za-z])"
        ),
    ),
    (
        "address",
        re.compile(
            r"((?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
            r"(?:특별시|광역시|특별자치시|특별자치도|도)?\s+[가-힣]+(?:시|구|군)\s+"
            r"[가-힣0-9]+(?:대로|로|번?길|동|읍|면)\s+\d+(?:-\d+)?(?:\s+\d+(?:동\s*\d+호|호|층))?)"
        ),
    ),
)


def is_valid_rrn(value: str) -> bool:
    """Validate Korean RRN / alien registration format (YYMMDD + optional '-' + 1..8 + 6 digits)."""
    if not isinstance(value, str):
        return False
    m = _RRN_RE.match(value.strip())
    if not m:
        return False
    yy, mm, dd, seventh = m.groups()
    century = 1900 if seventh in {"1", "2", "5", "6"} else 2000
    try:
        date(century + int(yy), int(mm), int(dd))
    except ValueError:
        return False
    return True


def detect_value_kind(value: str) -> str | None:
    """Classify a non-empty text cell as a hard_drop PII kind or None."""
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value).strip()
    if not text:
        return None

    rrn_match = _RRN_RE.match(text)
    if rrn_match and is_valid_rrn(text):
        seventh = rrn_match.group(4)
        return "alien_registration" if seventh in {"5", "6", "7", "8"} else "rrn"

    if _EMAIL_RE.match(text):
        return "email"
    if _DRIVERS_LICENSE_RE.match(text):
        return "drivers_license"
    if _PHONE_RE.match(text):
        return "phone"
    if _PASSPORT_RE.match(text):
        return "passport"
    if _KO_ADMIN_ADDRESS_RE.search(text) or _KO_ROAD_ADDRESS_RE.search(text) or _EN_ADDRESS_RE.match(text):
        return "address"
    return None


def is_hard_drop_column(
    header: str,
    values: Sequence[Any],
    threshold: float = 0.5,
) -> tuple[bool, str | None]:
    """Return (True, kind) if header is a hard_drop alias or >=threshold of text cells match PII."""
    norm = normalize_label(header)
    if norm in HARD_DROP_ALIASES:
        return True, _ALIAS_TO_KIND[norm]

    text_cells: list[str] = []
    for v in values:
        # Ignore numeric, boolean, and date/datetime cells so IDs and dates are never dropped by accident.
        if v is None or isinstance(v, (bool, int, float, date, datetime)):
            continue
        if isinstance(v, str) and v.strip():
            text_cells.append(v)

    if not text_cells:
        return False, None

    matched_kinds = [kind for v in text_cells if (kind := detect_value_kind(v)) is not None]
    if len(matched_kinds) / len(text_cells) >= threshold:
        counts = Counter(matched_kinds)
        dominant_kind = min(counts, key=lambda k: (-counts[k], k))
        return True, dominant_kind
    return False, None


def scan_text_for_hard_drop(text: str) -> list[tuple[str, str]]:
    """Scan HTML/text for hard_drop patterns and return ordered (kind, matched_text) tuples."""
    if not isinstance(text, str) or not text:
        return []

    findings: list[tuple[int, int, str, str]] = []
    occupied: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in occupied)

    for spec_kind, pattern in _SCAN_SPECS:
        for match in pattern.finditer(text):
            start, end = match.span(1)
            candidate = match.group(1)
            if _overlaps(start, end):
                continue
            if spec_kind == "rrn_or_alien":
                if not is_valid_rrn(candidate):
                    continue
                rrn_m = _RRN_RE.match(candidate)
                assert rrn_m is not None
                actual_kind = (
                    "alien_registration"
                    if rrn_m.group(4) in {"5", "6", "7", "8"}
                    else "rrn"
                )
            else:
                actual_kind = spec_kind
            occupied.append((start, end))
            findings.append((start, end, actual_kind, candidate))

    findings.sort(key=lambda item: (item[0], item[1], item[2]))
    return [(kind, value) for _, _, kind, value in findings]
