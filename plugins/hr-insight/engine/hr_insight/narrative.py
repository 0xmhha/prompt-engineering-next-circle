"""Narrative safety checks: strict whole-value number match and forbidden phrases (FR-37, FR-43)."""

from __future__ import annotations

import datetime
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

FIXED_ALLOWED_NUMBERS: frozenset[float] = frozenset({5.0, 10.0, 20.0, 30.0, 70.0, 95.0, 99.8})

_ISO_DATE_RE = re.compile(r"^(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})$")
_ISO_MONTH_RE = re.compile(r"^(?P<y>\d{4})-(?P<m>\d{1,2})$")
_INTERVAL_PCT_RE = re.compile(
    r"^(?P<lo>\d+(?:\.\d+)?)\s*[-~–]\s*(?P<hi>\d+(?:\.\d+)?)\s*%$"
)
_PURE_NUM_RE = re.compile(
    r"^(?P<sign>[-+])?(?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(?P<pct>%p|%)?$"
)

_KO_DATE_TEXT_RE = re.compile(
    r"(?<!\d)(?P<y>\d{4})\s*년\s*(?P<m>\d{1,2})\s*월\s*(?P<d>\d{1,2})\s*일"
)
_ISO_DATE_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<y>\d{4})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{1,2})(?!\d)"
)
_KO_MONTH_TEXT_RE = re.compile(
    r"(?<!\d)(?P<y>\d{4})\s*년\s*(?P<m>\d{1,2})\s*월(?!\s*\d+\s*일)"
)
_ISO_MONTH_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<y>\d{4})-(?P<m>0?[1-9]|1[0-2])(?![\d-])"
)

_KO_UNIT_GROUP = r"(?:개월|본부|명|건|일|년|배|점|개|곳|팀)"
_NUM_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.])"
    r"(?P<sign>(?<![0-9,])[-+])?"
    r"(?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    r"(?![A-Za-z0-9_.])"
    rf"(?:[ \t]*(?P<pct>%p|%)|(?P<ko_unit>{_KO_UNIT_GROUP})|[ \t]+(?P<ko_unit_ws>{_KO_UNIT_GROUP})(?![가-힣]))?"
)

_PLACEHOLDER_RE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


@dataclass(frozen=True)
class NarrativeCheckResult:
    """Result of validating an organization narrative or phrase table."""

    passed: bool
    errors: tuple[str, ...]
    extracted_numbers: tuple[str, ...]
    unmatched_numbers: tuple[str, ...]
    forbidden_matches: tuple[str, ...]


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _load_json_mapping(source: str | Path | Mapping[str, Any], label: str) -> Mapping[str, Any]:
    if isinstance(source, Mapping):
        return source
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"Missing {label} file: {path}")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, Mapping):
        raise ValueError(f"{label} must be a JSON object: {path}")
    return loaded


def _valid_date(y: int, m: int, d: int) -> datetime.date | None:
    try:
        return datetime.date(y, m, d)
    except ValueError:
        return None


def _add_date_variants(dt: datetime.date, allowed_strings: set[str]) -> None:
    iso = dt.isoformat()
    allowed_strings.add(iso)
    allowed_strings.add(f"{dt.year:04d}년 {dt.month}월 {dt.day}일")
    allowed_strings.add(f"{dt.year:04d}년 {dt.month:02d}월 {dt.day:02d}일")
    allowed_strings.add(f"{dt.year:04d}-{dt.month:02d}")
    allowed_strings.add(f"{dt.year:04d}년 {dt.month}월")
    allowed_strings.add(f"{dt.year:04d}년 {dt.month:02d}월")


def _add_float_with_equivalents(val: float, allowed_floats: set[float], *, check_proportion: bool) -> None:
    if not math.isfinite(val):
        return
    allowed_floats.add(val)
    rounded_1 = round(val, 1)
    if rounded_1 != 0.0:
        allowed_floats.add(rounded_1)
    if check_proportion and 0.0 <= val <= 1.0:
        for digits in (1, 2, 3, 4):
            allowed_floats.add(round(val * 100.0, digits))


def extract_numeric_tokens(text: str) -> list[dict[str, Any]]:
    """Extract normalized dates and standalone numeric/unit tokens from narrative text."""
    if not text:
        return []

    tokens: list[dict[str, Any]] = []
    masked_chars = list(text)

    def _consume_span(start: int, end: int) -> None:
        for idx in range(start, end):
            masked_chars[idx] = " "

    # 1. Full dates (Korean and ISO/slash/dot)
    for pattern in (_KO_DATE_TEXT_RE, _ISO_DATE_TEXT_RE):
        for m in pattern.finditer("".join(masked_chars)):
            y, mo, d = int(m.group("y")), int(m.group("m")), int(m.group("d"))
            dt = _valid_date(y, mo, d)
            norm = dt.isoformat() if dt is not None else m.group(0)
            tokens.append(
                {
                    "raw": m.group(0),
                    "kind": "date",
                    "normalized": norm,
                    "value": None,
                    "proportion_value": None,
                    "unit": "",
                    "start": m.start(),
                    "end": m.end(),
                }
            )
            _consume_span(m.start(), m.end())

    # 2. Year-month dates (Korean and ISO)
    for pattern in (_KO_MONTH_TEXT_RE, _ISO_MONTH_TEXT_RE):
        for m in pattern.finditer("".join(masked_chars)):
            y, mo = int(m.group("y")), int(m.group("m"))
            if not (1 <= mo <= 12):
                continue
            tokens.append(
                {
                    "raw": m.group(0),
                    "kind": "date_month",
                    "normalized": f"{y:04d}-{mo:02d}",
                    "value": None,
                    "proportion_value": None,
                    "unit": "",
                    "start": m.start(),
                    "end": m.end(),
                }
            )
            _consume_span(m.start(), m.end())

    # 3. Standalone numeric values with optional commas, decimals, %, %p, and Korean units
    remaining = "".join(masked_chars)
    for m in _NUM_TOKEN_RE.finditer(remaining):
        sign = m.group("sign") or ""
        raw_num = m.group("num").replace(",", "")
        unit = m.group("pct") or m.group("ko_unit") or m.group("ko_unit_ws") or ""
        signed_norm = ("-" + raw_num) if sign == "-" else raw_num
        val = float(signed_norm)
        is_pct = unit in ("%", "%p")
        prop_val = (val / 100.0) if is_pct else None
        tokens.append(
            {
                "raw": m.group(0),
                "kind": "percent" if is_pct else "number",
                "normalized": signed_norm,
                "value": val,
                "proportion_value": prop_val,
                "unit": unit,
                "start": m.start(),
                "end": m.end(),
            }
        )

    tokens.sort(key=lambda t: t["start"])
    return tokens


def collect_allowed_numbers(safe_summary: Mapping[str, Any]) -> tuple[set[str], set[float]]:
    """Collect exact allowed date strings and whole numeric values from safe_summary + constants."""
    allowed_strings: set[str] = set()
    allowed_floats: set[float] = set(FIXED_ALLOWED_NUMBERS)

    def _walk(obj: Any) -> None:
        if obj is None or isinstance(obj, bool):
            return
        if isinstance(obj, int):
            allowed_floats.add(float(obj))
            return
        if isinstance(obj, float):
            _add_float_with_equivalents(obj, allowed_floats, check_proportion=True)
            return
        if isinstance(obj, datetime.datetime):
            _add_date_variants(obj.date(), allowed_strings)
            return
        if isinstance(obj, datetime.date):
            _add_date_variants(obj, allowed_strings)
            return
        if isinstance(obj, str):
            s = obj.strip()
            if not s:
                return
            m_date = _ISO_DATE_RE.match(s)
            if m_date:
                dt = _valid_date(int(m_date.group("y")), int(m_date.group("m")), int(m_date.group("d")))
                if dt is not None:
                    _add_date_variants(dt, allowed_strings)
                return
            m_month = _ISO_MONTH_RE.match(s)
            if m_month:
                y, mo = int(m_month.group("y")), int(m_month.group("m"))
                if 1 <= mo <= 12:
                    allowed_strings.add(f"{y:04d}-{mo:02d}")
                    allowed_strings.add(f"{y:04d}년 {mo}월")
                    allowed_strings.add(f"{y:04d}년 {mo:02d}월")
                return
            m_intv = _INTERVAL_PCT_RE.match(s)
            if m_intv:
                allowed_strings.add(s)
                allowed_floats.add(float(m_intv.group("lo")))
                allowed_floats.add(float(m_intv.group("hi")))
                return
            m_num = _PURE_NUM_RE.match(s)
            if m_num:
                sign = "-" if m_num.group("sign") == "-" else ""
                num_str = sign + m_num.group("num").replace(",", "")
                val = float(num_str)
                has_pct = m_num.group("pct") is not None
                is_dec = "." in num_str
                _add_float_with_equivalents(
                    val,
                    allowed_floats,
                    check_proportion=(is_dec and not has_pct),
                )
                return
            return
        if isinstance(obj, Mapping):
            for k, v in obj.items():
                # 02-design.md §8.6: fairness audit belongs in safe_summary and HR-only HTML,
                # not in the organization file narrative.
                if str(k) == "fairness_audit":
                    continue
                _walk(v)
            return
        if isinstance(obj, (list, tuple, set, frozenset)):
            for item in obj:
                _walk(item)

    _walk(safe_summary)
    return allowed_strings, allowed_floats


def check_forbidden_phrases(text: str, forbidden_config: Mapping[str, Any]) -> list[str]:
    """Return deduplicated matched forbidden phrases using case- and whitespace-normalized matching."""
    if not text:
        return []
    norm_text = _normalize_ws(text).casefold()
    phrases: list[str] = []
    seen_candidates: set[str] = set()

    ordered_keys = [k for k in ("korean", "english") if k in forbidden_config]
    for k in forbidden_config:
        if k not in ordered_keys:
            ordered_keys.append(k)

    for key in ordered_keys:
        val = forbidden_config.get(key)
        if not isinstance(val, list):
            continue
        for item in val:
            if isinstance(item, str) and item.strip():
                norm_item = _normalize_ws(item).casefold()
                if norm_item not in seen_candidates:
                    seen_candidates.add(norm_item)
                    phrases.append(item)

    matches: list[str] = []
    for phrase in phrases:
        if _normalize_ws(phrase).casefold() in norm_text:
            matches.append(phrase)
    return matches


def _float_in_allowed(val: float, allowed_floats: set[float]) -> bool:
    return any(math.isclose(val, af, rel_tol=0.0, abs_tol=1e-9) for af in allowed_floats)


def _token_matches_allowed(
    tok: Mapping[str, Any],
    allowed_strings: set[str],
    allowed_floats: set[float],
) -> bool:
    kind = tok["kind"]
    if kind in ("date", "date_month"):
        return tok["normalized"] in allowed_strings or tok["raw"] in allowed_strings

    if tok["normalized"] in allowed_strings or tok["raw"] in allowed_strings:
        return True
    val = tok.get("value")
    if val is not None and _float_in_allowed(float(val), allowed_floats):
        return True
    prop_val = tok.get("proportion_value")
    if prop_val is not None and _float_in_allowed(float(prop_val), allowed_floats):
        return True
    return False


def _collect_safe_label_spans(text: str, safe_summary: Mapping[str, Any]) -> list[tuple[int, int]]:
    """Find character spans in text matching exact non-numeric label strings in safe_summary."""
    labels: set[str] = set()

    def _walk_labels(obj: Any) -> None:
        if isinstance(obj, str):
            s = obj.strip()
            if s and any(ch.isalpha() for ch in s) and any(ch.isdigit() for ch in s):
                labels.add(s)
        elif isinstance(obj, Mapping):
            for v in obj.values():
                _walk_labels(v)
        elif isinstance(obj, (list, tuple, set, frozenset)):
            for item in obj:
                _walk_labels(item)

    _walk_labels(safe_summary)
    spans: list[tuple[int, int]] = []
    for label in labels:
        start = 0
        while True:
            idx = text.find(label, start)
            if idx == -1:
                break
            spans.append((idx, idx + len(label)))
            start = idx + len(label)
    return spans


def _token_in_label_span(tok: Mapping[str, Any], label_spans: Sequence[tuple[int, int]]) -> bool:
    t_start = int(tok["start"])
    t_end = int(tok["end"])
    return any(s <= t_start and t_end <= e for s, e in label_spans)


def validate_org_narrative(
    text: str,
    safe_summary: Mapping[str, Any],
    forbidden_path: str | Path | Mapping[str, Any],
) -> NarrativeCheckResult:
    """Validate LLM organization narrative against safe_summary numbers and forbidden phrases (FR-43)."""
    if not isinstance(text, str) or not text.strip():
        return NarrativeCheckResult(
            passed=False,
            errors=("Organization narrative must not be empty.",),
            extracted_numbers=(),
            unmatched_numbers=(),
            forbidden_matches=(),
        )

    forbidden_cfg = _load_json_mapping(forbidden_path, "forbidden-phrases")
    tokens = extract_numeric_tokens(text)
    allowed_strings, allowed_floats = collect_allowed_numbers(safe_summary)
    label_spans = _collect_safe_label_spans(text, safe_summary)

    extracted = tuple(str(tok["normalized"]) for tok in tokens)
    unmatched = tuple(
        str(tok["normalized"])
        for tok in tokens
        if not _token_matches_allowed(tok, allowed_strings, allowed_floats)
        and not _token_in_label_span(tok, label_spans)
    )
    forbidden = tuple(check_forbidden_phrases(text, forbidden_cfg))

    errors: list[str] = []
    if unmatched:
        errors.append(f"Unmatched numbers/dates not found in safe_summary: {', '.join(unmatched)}")
    if forbidden:
        errors.append(f"Forbidden phrases detected: {', '.join(forbidden)}")

    return NarrativeCheckResult(
        passed=(len(errors) == 0),
        errors=tuple(errors),
        extracted_numbers=extracted,
        unmatched_numbers=unmatched,
        forbidden_matches=forbidden,
    )


def validate_phrase_table(
    phrases_path: str | Path | Mapping[str, Any],
    forbidden_path: str | Path | Mapping[str, Any],
    expected_signal_ids: Sequence[str],
) -> NarrativeCheckResult:
    """Validate phrases.ko.json for 1-to-1 coverage, zero non-placeholder digits, and zero forbidden text."""
    try:
        phrases_cfg = _load_json_mapping(phrases_path, "phrases")
        forbidden_cfg = _load_json_mapping(forbidden_path, "forbidden-phrases")
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        return NarrativeCheckResult(
            passed=False,
            errors=(str(exc),),
            extracted_numbers=(),
            unmatched_numbers=(),
            forbidden_matches=(),
        )

    errors: list[str] = []
    found_digits: list[str] = []
    forbidden_found: list[str] = []
    seen_forbidden: set[str] = set()

    drivers = phrases_cfg.get("drivers")
    actions = phrases_cfg.get("actions")
    if not isinstance(drivers, Mapping):
        errors.append("Phrase table must contain a 'drivers' object.")
        drivers = {}
    if not isinstance(actions, Mapping):
        errors.append("Phrase table must contain an 'actions' object.")
        actions = {}

    expected_set = set(expected_signal_ids)
    driver_keys = set(drivers.keys())
    missing_drivers = sorted(expected_set - driver_keys)
    extra_drivers = sorted(driver_keys - expected_set)
    if missing_drivers:
        errors.append(f"Missing driver IDs in phrase table: {', '.join(missing_drivers)}")
    if extra_drivers:
        errors.append(f"Unexpected extra driver IDs in phrase table: {', '.join(extra_drivers)}")

    referenced_actions: set[str] = set()

    def _inspect_text(label: str, value: Any) -> None:
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{label} must be a non-empty string.")
            return
        stripped = _PLACEHOLDER_RE.sub("", value)
        digits = re.findall(r"\d+", stripped)
        if digits:
            found_digits.extend(digits)
            errors.append(f"{label} contains hardcoded digits outside placeholders: {', '.join(digits)}")
        for match in check_forbidden_phrases(value, forbidden_cfg):
            if match not in seen_forbidden:
                seen_forbidden.add(match)
                forbidden_found.append(match)
            errors.append(f"{label} contains forbidden phrase: {match!r}")

    for sid in sorted(driver_keys):
        drv = drivers[sid]
        if not isinstance(drv, Mapping):
            errors.append(f"drivers[{sid!r}] must be an object.")
            continue
        _inspect_text(f"drivers[{sid!r}].title", drv.get("title"))
        _inspect_text(f"drivers[{sid!r}].template", drv.get("template"))
        aid = drv.get("action_id")
        if not isinstance(aid, str) or not aid.strip():
            errors.append(f"drivers[{sid!r}].action_id must be a non-empty string.")
        else:
            referenced_actions.add(aid)
            if aid not in actions:
                errors.append(f"drivers[{sid!r}] references missing action_id {aid!r}.")

    action_keys = set(actions.keys())
    orphan_actions = sorted(action_keys - referenced_actions)
    if orphan_actions:
        errors.append(f"Orphan unreferenced action IDs in phrase table: {', '.join(orphan_actions)}")

    for aid in sorted(action_keys):
        act = actions[aid]
        if not isinstance(act, Mapping):
            errors.append(f"actions[{aid!r}] must be an object.")
            continue
        _inspect_text(f"actions[{aid!r}].title", act.get("title"))
        _inspect_text(f"actions[{aid!r}].text", act.get("text"))

    digits_tuple = tuple(found_digits)
    return NarrativeCheckResult(
        passed=(len(errors) == 0),
        errors=tuple(errors),
        extracted_numbers=digits_tuple,
        unmatched_numbers=digits_tuple,
        forbidden_matches=tuple(forbidden_found),
    )
