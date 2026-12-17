"""Typed canonical table loader with hard-drop, audit segregation, and objector removal."""

from __future__ import annotations

import datetime
import math
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pii_masker.detectors import is_hard_drop_column

from hr_insight.schema import CANONICAL_TABLES, ColumnClass, ColumnSpec
from hr_insight.xlsx import WorkbookData, XlsxFormatError, excel_serial_to_date

HEALTH_LEAVE_TYPES: frozenset[str] = frozenset(
    {
        "병가",
        "출산휴가",
        "육아휴직",
        "가족돌봄휴가",
        "sick",
        "medical",
        "maternity",
        "parental",
        "family_care",
    }
)
ON_LEAVE_STATUSES: frozenset[str] = frozenset({"휴직", "on_leave", "leave"})

_NORMALIZED_HEALTH_LEAVE_TYPES: frozenset[str] = frozenset(
    re.sub(r"[\s_\-()\[\]]+", "", unicodedata.normalize("NFKC", item).strip().lower())
    for item in HEALTH_LEAVE_TYPES
)
_HEALTH_LEAVE_KEYWORDS: tuple[str, ...] = (
    "병가",
    "질병",
    "상해",
    "건강",
    "진료",
    "출산",
    "육아",
    "가족돌봄",
    "난임",
    "유산",
    "사산",
    "sick",
    "medical",
    "health",
    "injury",
    "maternity",
    "paternity",
    "parental",
    "familycare",
    "caregiver",
)

_DATE_SEP_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_DATETIME_SEP_RE = re.compile(
    r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})[T\s]\d{1,2}:\d{2}"
)
_DATE_COMPACT_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_MONTH_SEP_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})$")
_MONTH_COMPACT_RE = re.compile(r"^(\d{4})(\d{2})$")
_MONTH_KO_RE = re.compile(r"^(\d{4})\s*년\s*(\d{1,2})\s*월(?:\s*\d{1,2}\s*일)?$")
_NUMERIC_TEXT_RE = re.compile(r"^\d+(?:\.\d+)?$")

_TRUE_BOOL_STRS = frozenset({"true", "1", "yes", "y", "t", "o", "예", "대상"})
_FALSE_BOOL_STRS = frozenset({"false", "0", "no", "n", "f", "x", "아니오", "비대상"})


class LoadError(ValueError):
    """Raised when exclude-ids files, mappings, or typed cell values are invalid."""


@dataclass
class LoadedWorkbook:
    """Loaded canonical tables with identifiers, audit attributes, and labels segregated."""

    tables: dict[str, list[dict[str, Any]]]
    audit_tables: dict[str, list[dict[str, Any]]]
    identifiers_by_id: dict[str, str]
    dropped_hard_drop_columns: tuple[dict[str, Any], ...]
    excluded_objector_count: int
    labels: list[dict[str, Any]] | None
    date1904: bool
    survey_identified: bool = False
    column_classes: dict[str, dict[str, str]] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


def _normalize_leave_token(val: Any) -> str:
    if val is None:
        return ""
    normalized = unicodedata.normalize("NFKC", str(val)).strip().lower()
    return re.sub(r"[\s_\-()\[\]]+", "", normalized)


def is_health_leave_type(leave_type: Any) -> bool:
    """Return True if leave_type belongs to health/family protected leave categories."""
    token = _normalize_leave_token(leave_type)
    if not token:
        return False
    return token in _NORMALIZED_HEALTH_LEAVE_TYPES or any(
        kw in token for kw in _HEALTH_LEAVE_KEYWORDS
    )


def read_exclude_ids_file(path: str | Path) -> set[str]:
    """Read local objector employee IDs file (one ID per line; ignores blanks and # comments)."""
    p = Path(path)
    try:
        content = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise LoadError(f"Failed to read exclude-ids file {p}: {exc}") from exc

    excluded: set[str] = set()
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        excluded.add(line)
    return excluded


def parse_date_value(val: Any, date1904: bool = False) -> datetime.date | None:
    """Parse date/datetime, ISO/slash date string, or Excel numeric serial to datetime.date."""
    if val is None:
        return None
    if isinstance(val, bool):
        raise LoadError(f"Invalid boolean value for date column: {val!r}")
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    if isinstance(val, (int, float)):
        try:
            return excel_serial_to_date(val, date1904=date1904)
        except XlsxFormatError as exc:
            raise LoadError(f"Invalid Excel date serial {val!r}: {exc}") from exc
    if isinstance(val, str):
        text = val.strip()
        if not text:
            return None
        match = _DATE_SEP_RE.match(text) or _DATETIME_SEP_RE.match(text)
        if match:
            try:
                return datetime.date(
                    int(match.group(1)), int(match.group(2)), int(match.group(3))
                )
            except ValueError as exc:
                raise LoadError(f"Invalid calendar date {val!r}: {exc}") from exc
        compact = _DATE_COMPACT_RE.match(text)
        if compact:
            try:
                return datetime.date(
                    int(compact.group(1)), int(compact.group(2)), int(compact.group(3))
                )
            except ValueError as exc:
                raise LoadError(f"Invalid compact date {val!r}: {exc}") from exc
        if _NUMERIC_TEXT_RE.match(text):
            try:
                return excel_serial_to_date(float(text), date1904=date1904)
            except XlsxFormatError as exc:
                raise LoadError(f"Invalid numeric date string {val!r}: {exc}") from exc
        raise LoadError(f"Invalid date string: {val!r}")
    raise LoadError(f"Unsupported date value type: {type(val).__name__}")


def parse_month_value(val: Any, date1904: bool = False) -> str | None:
    """Normalize date/datetime/'YYYY-MM'/'YYYY-MM-DD'/'YYYYMM' into 'YYYY-MM'."""
    if val is None:
        return None
    if isinstance(val, bool):
        raise LoadError(f"Invalid boolean value for month column: {val!r}")
    if isinstance(val, (datetime.datetime, datetime.date)):
        return f"{val.year:04d}-{val.month:02d}"
    if isinstance(val, (int, float)):
        if not math.isfinite(val):
            raise LoadError(f"Non-finite numeric month value: {val!r}")
        if float(val).is_integer():
            ival = int(val)
            if 190001 <= ival <= 299912:
                year, month = divmod(ival, 100)
                if 1 <= month <= 12:
                    return f"{year:04d}-{month:02d}"
                raise LoadError(f"Invalid YYYYMM month value: {val!r}")
        try:
            dt = excel_serial_to_date(val, date1904=date1904)
            return f"{dt.year:04d}-{dt.month:02d}"
        except XlsxFormatError as exc:
            raise LoadError(f"Invalid numeric month value {val!r}: {exc}") from exc
    if isinstance(val, str):
        text = val.strip()
        if not text:
            return None
        for pattern in (_MONTH_SEP_RE, _MONTH_COMPACT_RE, _MONTH_KO_RE):
            m = pattern.match(text)
            if m:
                year, month = int(m.group(1)), int(m.group(2))
                if 1900 <= year <= 2999 and 1 <= month <= 12:
                    return f"{year:04d}-{month:02d}"
                raise LoadError(f"Out-of-range month value: {val!r}")
        dt = parse_date_value(text, date1904=date1904)
        if dt is None:
            return None
        return f"{dt.year:04d}-{dt.month:02d}"
    raise LoadError(f"Unsupported month value type: {type(val).__name__}")


def _coerce_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if not math.isfinite(val):
            raise LoadError(f"Non-finite float in string field: {val!r}")
        return str(int(val)) if val.is_integer() else str(val)
    if isinstance(val, datetime.datetime):
        return val.date().isoformat()
    if isinstance(val, datetime.date):
        return val.isoformat()
    text = str(val).strip()
    return text if text else None


def _coerce_int(val: Any) -> int | None:
    if val is None:
        return None
    if isinstance(val, bool):
        raise LoadError(f"Invalid boolean value for int column: {val!r}")
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if not math.isfinite(val) or not val.is_integer():
            raise LoadError(f"Invalid non-integer float for int column: {val!r}")
        return int(val)
    if isinstance(val, str):
        text = val.strip().replace(",", "")
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            try:
                fval = float(text)
            except ValueError as exc:
                raise LoadError(f"Invalid integer string: {val!r}") from exc
            if not math.isfinite(fval) or not fval.is_integer():
                raise LoadError(f"Invalid integer string: {val!r}")
            return int(fval)
    raise LoadError(f"Unsupported int value type: {type(val).__name__}")


def _coerce_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool):
        raise LoadError(f"Invalid boolean value for float column: {val!r}")
    if isinstance(val, (int, float)):
        fval = float(val)
        if not math.isfinite(fval):
            raise LoadError(f"Non-finite float value: {val!r}")
        return fval
    if isinstance(val, str):
        text = val.strip().replace(",", "")
        if not text:
            return None
        try:
            fval = float(text)
        except ValueError as exc:
            raise LoadError(f"Invalid float string: {val!r}") from exc
        if not math.isfinite(fval):
            raise LoadError(f"Non-finite float string: {val!r}")
        return fval
    raise LoadError(f"Unsupported float value type: {type(val).__name__}")


def _coerce_bool(val: Any) -> bool | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        if val == 1:
            return True
        if val == 0:
            return False
        raise LoadError(f"Invalid numeric bool value: {val!r}")
    if isinstance(val, str):
        token = val.strip().lower()
        if not token:
            return None
        if token in _TRUE_BOOL_STRS:
            return True
        if token in _FALSE_BOOL_STRS:
            return False
        raise LoadError(f"Invalid boolean string: {val!r}")
    raise LoadError(f"Unsupported bool value type: {type(val).__name__}")


def _coerce_value(val: Any, value_type: str, *, date1904: bool) -> Any:
    if value_type == "str":
        return _coerce_str(val)
    if value_type == "int":
        return _coerce_int(val)
    if value_type == "float":
        return _coerce_float(val)
    if value_type == "bool":
        return _coerce_bool(val)
    if value_type == "date":
        return parse_date_value(val, date1904=date1904)
    if value_type == "month":
        return parse_month_value(val, date1904=date1904)
    raise LoadError(f"Unknown canonical value_type: {value_type!r}")


def _collect_employee_ids(
    tables: dict[str, list[dict[str, Any]]],
    audit_tables: dict[str, list[dict[str, Any]]],
    identifiers_by_id: dict[str, str],
    labels: list[dict[str, Any]] | None,
) -> set[str]:
    emp_ids: set[str] = set(identifiers_by_id.keys())
    for rows in tables.values():
        for row in rows:
            eid = row.get("employee_id")
            if eid is not None:
                emp_ids.add(eid)
    for rows in audit_tables.values():
        for row in rows:
            eid = row.get("employee_id")
            if eid is not None:
                emp_ids.add(eid)
    if labels:
        for row in labels:
            eid = row.get("employee_id")
            if eid is not None:
                emp_ids.add(eid)
    return emp_ids


def load_tables(
    wb: WorkbookData,
    mapping_result: dict[str, Any],
    *,
    exclude_ids: set[str] | None = None,
    include_labels: bool = False,
    survey_identified: bool = False,
) -> LoadedWorkbook:
    """Build typed canonical tables while dropping PII/unknowns and segregating audit/label data."""
    ignored_sheets = set(mapping_result.get("ignored_sheets", []))
    mapped_entries: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in mapping_result.get("mapped", []):
        mapped_entries[(str(entry["sheet"]), str(entry["header"]))] = entry

    tables: dict[str, list[dict[str, Any]]] = {}
    audit_employees_map: dict[str, dict[str, Any]] = {}
    audit_employees_order: list[str] = []
    attendance_sick_days: list[dict[str, Any]] = []
    health_leave_requests: list[dict[str, Any]] = []
    identifiers_by_id: dict[str, str] = {}
    dropped_hard_drop: list[dict[str, Any]] = []
    column_classes: dict[str, dict[str, str]] = {}
    label_rows: list[dict[str, Any]] = []

    for sheet_name, sheet in wb.sheets.items():
        if sheet_name in ignored_sheets:
            continue

        # Never read or inspect exit_labels cell values unless include_labels=True.
        sheet_mapped = [
            mapped_entries[(sheet_name, hdr)]
            for hdr in sheet.headers
            if (sheet_name, hdr) in mapped_entries
        ]
        if (
            not include_labels
            and sheet_mapped
            and all(
                e.get("canonical_table") == "exit_labels"
                or e.get("column_class") == ColumnClass.LABEL.value
                for e in sheet_mapped
            )
        ):
            continue

        active_cols_by_table: dict[str, list[tuple[int, ColumnSpec]]] = {}
        for col_idx, header in enumerate(sheet.headers):
            entry = mapped_entries.get((sheet_name, header))
            if (
                not include_labels
                and entry is not None
                and (
                    entry.get("canonical_table") == "exit_labels"
                    or entry.get("column_class") == ColumnClass.LABEL.value
                )
            ):
                continue

            col_values = [
                row[col_idx] if col_idx < len(row) else None for row in sheet.rows
            ]
            is_hd, hd_reason = is_hard_drop_column(header, col_values)
            if is_hd:
                dropped_hard_drop.append(
                    {
                        "sheet": sheet_name,
                        "header": header,
                        "reason": hd_reason or "hard_drop",
                    }
                )
                continue

            if entry is None:
                continue

            if entry.get("column_class") == ColumnClass.HARD_DROP.value:
                dropped_hard_drop.append(
                    {
                        "sheet": sheet_name,
                        "header": header,
                        "reason": str(entry.get("canonical_column") or "hard_drop"),
                    }
                )
                continue

            canon_table = entry.get("canonical_table")
            canon_col = entry.get("canonical_column")
            if canon_table not in CANONICAL_TABLES:
                raise LoadError(
                    f"Unknown canonical_table {canon_table!r} for {sheet_name}.{header}"
                )
            tspec = CANONICAL_TABLES[canon_table]
            if canon_col not in tspec.columns:
                raise LoadError(
                    f"Unknown canonical_column {canon_table}.{canon_col} for {sheet_name}.{header}"
                )
            cspec = tspec.columns[canon_col]
            active_cols_by_table.setdefault(canon_table, []).append((col_idx, cspec))

        for canon_table, col_specs in active_cols_by_table.items():
            if canon_table == "exit_labels" and not include_labels:
                continue

            if canon_table != "exit_labels":
                tables.setdefault(canon_table, [])
                tbl_classes = column_classes.setdefault(canon_table, {})
                for _, cspec in col_specs:
                    if cspec.column_class == ColumnClass.AUDIT_ONLY.value:
                        continue
                    if cspec.canonical_column == "name":
                        continue
                    if (
                        canon_table == "survey_answers"
                        and cspec.canonical_column == "value"
                    ):
                        tbl_classes[cspec.canonical_column] = (
                            ColumnClass.FEATURE.value
                            if survey_identified
                            else ColumnClass.AGGREGATE_ONLY.value
                        )
                    else:
                        tbl_classes[cspec.canonical_column] = cspec.column_class

            has_sick_days = canon_table == "attendance_monthly" and any(
                cs.canonical_column == "sick_days" for _, cs in col_specs
            )

            for raw_row in sheet.rows:
                coerced: dict[str, Any] = {}
                for col_idx, cspec in col_specs:
                    raw_val = raw_row[col_idx] if col_idx < len(raw_row) else None
                    coerced[cspec.canonical_column] = _coerce_value(
                        raw_val, cspec.value_type, date1904=wb.date1904
                    )

                if all(v is None for v in coerced.values()):
                    continue

                if canon_table == "exit_labels":
                    label_rows.append(coerced)
                    continue

                emp_id = coerced.get("employee_id")
                name_val = coerced.get("name")
                if emp_id is not None and name_val is not None:
                    if canon_table == "employees_current" or emp_id not in identifiers_by_id:
                        identifiers_by_id[emp_id] = name_val

                feature_row: dict[str, Any] = {}
                audit_vals: dict[str, Any] = {}
                for _, cspec in col_specs:
                    cname = cspec.canonical_column
                    if cname == "name":
                        continue
                    if cspec.column_class == ColumnClass.AUDIT_ONLY.value:
                        audit_vals[cname] = coerced[cname]
                    else:
                        feature_row[cname] = coerced[cname]

                if audit_vals and canon_table in ("employees_current", "employees_master"):
                    if emp_id is not None:
                        if emp_id not in audit_employees_map:
                            audit_employees_map[emp_id] = {"employee_id": emp_id}
                            audit_employees_order.append(emp_id)
                        audit_employees_map[emp_id].update(audit_vals)

                if has_sick_days:
                    attendance_sick_days.append(
                        {
                            "employee_id": emp_id,
                            "pay_month": feature_row.get("pay_month"),
                            "sick_days": audit_vals.get("sick_days"),
                        }
                    )

                if canon_table == "leave_requests" and is_health_leave_type(
                    feature_row.get("leave_type")
                ):
                    health_leave_requests.append(feature_row)
                elif feature_row:
                    tables[canon_table].append(feature_row)

    audit_tables: dict[str, list[dict[str, Any]]] = {
        "employees": [audit_employees_map[eid] for eid in audit_employees_order],
        "attendance_sick_days": attendance_sick_days,
        "health_leave_requests": health_leave_requests,
    }

    if include_labels:
        tables["exit_labels"] = list(label_rows)
        labels_out: list[dict[str, Any]] | None = label_rows
    else:
        labels_out = None

    # Normalize exclude_ids and remove objectors BEFORE any downstream step (D31 / FR-9b).
    norm_exclude: set[str] = set()
    if exclude_ids:
        for raw_id in exclude_ids:
            coerced_id = _coerce_str(raw_id)
            if coerced_id is not None:
                norm_exclude.add(coerced_id)

    all_emp_ids = _collect_employee_ids(tables, audit_tables, identifiers_by_id, labels_out)
    matched_excluded = all_emp_ids & norm_exclude
    excluded_objector_count = len(matched_excluded)

    if matched_excluded:
        excluded_response_ids = {
            r["response_id"]
            for r in tables.get("survey_responses", [])
            if r.get("employee_id") in matched_excluded and r.get("response_id") is not None
        }
        for tname, rows in tables.items():
            if tname == "survey_answers" and excluded_response_ids:
                tables[tname] = [
                    r
                    for r in rows
                    if r.get("employee_id") not in matched_excluded
                    and r.get("response_id") not in excluded_response_ids
                ]
            else:
                tables[tname] = [
                    r for r in rows if r.get("employee_id") not in matched_excluded
                ]
        for aname, rows in audit_tables.items():
            audit_tables[aname] = [
                r for r in rows if r.get("employee_id") not in matched_excluded
            ]
        for eid in matched_excluded:
            identifiers_by_id.pop(eid, None)
        if labels_out is not None:
            labels_out = [
                r for r in labels_out if r.get("employee_id") not in matched_excluded
            ]

    metadata = {
        "survey_identified": survey_identified,
        "column_classes": column_classes,
    }
    return LoadedWorkbook(
        tables=tables,
        audit_tables=audit_tables,
        identifiers_by_id=identifiers_by_id,
        dropped_hard_drop_columns=tuple(dropped_hard_drop),
        excluded_objector_count=excluded_objector_count,
        labels=labels_out,
        date1904=wb.date1904,
        survey_identified=survey_identified,
        column_classes=column_classes,
        metadata=metadata,
    )
