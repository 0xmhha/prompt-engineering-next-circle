"""Deterministic 3-stage column mapping chain and template generator."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from hr_insight.schema import CANONICAL_TABLES, VALID_COLUMN_CLASSES, ColumnClass

_SEP_COLLAPSE_RE = re.compile(r"[\s_\-\u2010-\u2015\u2212]+")


class MappingError(ValueError):
    """Raised when mapping config or user mapping input is invalid or violates policy."""


def normalize_header(name: str) -> str:
    """Normalize header with NFKC, control stripping, lowercasing, and separator collapse."""
    if name is None:
        return ""
    text = unicodedata.normalize("NFKC", str(name))
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf"))
    text = text.strip().lower()
    text = _SEP_COLLAPSE_RE.sub("_", text)
    return text.strip("_")


def load_aliases(path: str | Path) -> dict[str, Any]:
    """Load and validate aliases.json."""
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MappingError(f"Failed to load aliases file {p}: {exc}") from exc

    if not isinstance(raw, dict):
        raise MappingError("aliases.json must be a JSON object")

    ignored_sheets = {
        normalize_header(s): str(s) for s in raw.get("ignored_sheets", [])
    }
    sheet_aliases: dict[str, str] = {}
    for k, table in raw.get("sheet_aliases", {}).items():
        if table not in CANONICAL_TABLES:
            raise MappingError(f"Unknown canonical table in sheet_aliases: {table!r}")
        sheet_aliases[normalize_header(k)] = table

    hard_drop_aliases: dict[str, str] = {
        normalize_header(k): str(v)
        for k, v in raw.get("hard_drop_aliases", {}).items()
    }

    table_aliases: dict[str, dict[str, str]] = {}
    for table, col_map in raw.get("table_aliases", {}).items():
        if table not in CANONICAL_TABLES:
            raise MappingError(f"Unknown canonical table in table_aliases: {table!r}")
        norm_map: dict[str, str] = {}
        for alias, canon_col in col_map.items():
            if canon_col not in CANONICAL_TABLES[table].columns:
                raise MappingError(
                    f"Unknown canonical column {table}.{canon_col} in table_aliases"
                )
            norm_map[normalize_header(alias)] = canon_col
        table_aliases[table] = norm_map

    global_aliases: dict[str, dict[str, str]] = {}
    for alias, target in raw.get("global_aliases", {}).items():
        table = target.get("canonical_table", "")
        canon_col = target.get("canonical_column", "")
        if table not in CANONICAL_TABLES or canon_col not in CANONICAL_TABLES[table].columns:
            raise MappingError(
                f"Invalid global_aliases target {table!r}.{canon_col!r} for {alias!r}"
            )
        global_aliases[normalize_header(alias)] = {
            "canonical_table": table,
            "canonical_column": canon_col,
        }

    # Build index of normalized column aliases that uniquely identify a single table
    alias_to_tables: dict[str, set[str]] = {}
    for table, col_map in table_aliases.items():
        for norm_col in col_map:
            alias_to_tables.setdefault(norm_col, set()).add(table)
    unique_table_indicators = {
        norm_col: next(iter(tables))
        for norm_col, tables in alias_to_tables.items()
        if len(tables) == 1
    }

    return {
        "ignored_sheets": ignored_sheets,
        "sheet_aliases": sheet_aliases,
        "hard_drop_aliases": hard_drop_aliases,
        "table_aliases": table_aliases,
        "global_aliases": global_aliases,
        "unique_table_indicators": unique_table_indicators,
    }


def load_fixture_mapping(path: str | Path) -> dict[str, Any]:
    """Load and validate mapping-fixture.json."""
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MappingError(f"Failed to load fixture mapping file {p}: {exc}") from exc

    if not isinstance(raw, dict) or "sheets" not in raw:
        raise MappingError("mapping-fixture.json must contain a 'sheets' object")

    for sheet_name, spec in raw["sheets"].items():
        table = spec.get("canonical_table", "")
        if table not in CANONICAL_TABLES:
            raise MappingError(
                f"Fixture sheet {sheet_name!r} maps to unknown table {table!r}"
            )
        for col_name, col_info in spec.get("columns", {}).items():
            canon_col = col_info.get("canonical_column", "")
            col_class = col_info.get("column_class", "")
            if canon_col not in CANONICAL_TABLES[table].columns:
                raise MappingError(
                    f"Fixture column {sheet_name}.{col_name} maps to unknown {table}.{canon_col}"
                )
            expected_class = CANONICAL_TABLES[table].columns[canon_col].column_class
            if col_class != expected_class:
                raise MappingError(
                    f"Fixture class mismatch for {table}.{canon_col}: {col_class!r} != {expected_class!r}"
                )
    return raw


def _extract_sheets(inspect_report: dict[str, Any]) -> list[dict[str, Any]]:
    raw_sheets = inspect_report.get("sheets")
    if isinstance(raw_sheets, list):
        return [
            {
                "name": str(s["name"]),
                "columns": [str(c) for c in s.get("columns", [])],
                "row_count": int(s.get("row_count", 0)),
            }
            for s in raw_sheets
        ]
    if isinstance(raw_sheets, dict):
        return [
            {
                "name": str(name),
                "columns": [str(c) for c in info.get("columns", [])],
                "row_count": int(info.get("row_count", 0)),
            }
            for name, info in raw_sheets.items()
        ]
    raise MappingError("inspect_report must contain 'sheets' as a list or dict")


def _matches_fixture(sheets: list[dict[str, Any]], fixture_mapping: dict[str, Any]) -> bool:
    ignored_cfg = fixture_mapping.get("ignored_sheets", {})
    sheets_cfg = fixture_mapping["sheets"]
    expected_names = set(sheets_cfg.keys()) | set(ignored_cfg.keys())
    actual_names = [s["name"] for s in sheets]
    if len(actual_names) != len(set(actual_names)):
        return False
    if set(actual_names) != expected_names:
        return False

    for s in sheets:
        name = s["name"]
        cols = s["columns"]
        if len(cols) != len(set(cols)):
            return False
        if name in ignored_cfg:
            if set(cols) != set(ignored_cfg[name]):
                return False
        else:
            if set(cols) != set(sheets_cfg[name]["columns"].keys()):
                return False
    return True


def _infer_sheet_table(sheet: dict[str, Any], aliases: dict[str, Any]) -> str | None:
    norm_sheet = normalize_header(sheet["name"])
    if norm_sheet in aliases["sheet_aliases"]:
        return aliases["sheet_aliases"][norm_sheet]

    indicators = aliases["unique_table_indicators"]
    votes: set[str] = set()
    for col in sheet["columns"]:
        norm_col = normalize_header(col)
        if norm_col in indicators:
            votes.add(indicators[norm_col])
    if len(votes) == 1:
        return next(iter(votes))
    return None


def _parse_user_mapping(path: str | Path) -> dict[tuple[str, str], dict[str, str]]:
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MappingError(f"Failed to load user mapping file {p}: {exc}") from exc

    entries: list[dict[str, Any]] = []
    if isinstance(raw, list):
        entries = [e for e in raw if isinstance(e, dict)]
    elif isinstance(raw, dict):
        if isinstance(raw.get("mappings"), list):
            entries = [e for e in raw["mappings"] if isinstance(e, dict)]
        elif isinstance(raw.get("columns"), list):
            entries = [e for e in raw["columns"] if isinstance(e, dict)]
        else:
            for sheet_name, col_dict in raw.items():
                if isinstance(col_dict, dict):
                    for header, info in col_dict.items():
                        if isinstance(info, dict):
                            item = dict(info)
                            item.setdefault("sheet", sheet_name)
                            item.setdefault("header", header)
                            entries.append(item)
    else:
        raise MappingError("User mapping file must be a JSON object or array")

    parsed: dict[tuple[str, str], dict[str, str]] = {}
    for item in entries:
        sheet = str(item.get("sheet", "")).strip()
        header = str(item.get("header", ""))
        canon_table = str(item.get("canonical_table", "") or "").strip()
        canon_col = str(item.get("canonical_column", "") or "").strip()
        col_class = str(item.get("column_class", "") or "").strip()

        if not sheet or not header:
            raise MappingError(f"User mapping entry missing sheet/header: {item!r}")

        if not canon_col and not col_class and not canon_table:
            continue

        allowed_user_classes = VALID_COLUMN_CLASSES | {"ignore"}
        if col_class not in allowed_user_classes:
            raise MappingError(
                f"Invalid column_class {col_class!r} for {sheet}.{header}"
            )

        if col_class == "ignore":
            parsed[(sheet, header)] = {
                "canonical_table": "",
                "canonical_column": "",
                "column_class": "ignore",
            }
            continue

        if col_class == ColumnClass.HARD_DROP.value:
            parsed[(sheet, header)] = {
                "canonical_table": "",
                "canonical_column": canon_col or normalize_header(header),
                "column_class": ColumnClass.HARD_DROP.value,
            }
            continue

        if canon_table not in CANONICAL_TABLES:
            raise MappingError(
                f"Unknown canonical_table {canon_table!r} for {sheet}.{header}"
            )
        if canon_col not in CANONICAL_TABLES[canon_table].columns:
            raise MappingError(
                f"Unknown canonical_column {canon_table}.{canon_col} for {sheet}.{header}"
            )
        expected_class = CANONICAL_TABLES[canon_table].columns[canon_col].column_class
        if col_class != expected_class:
            raise MappingError(
                f"Policy violation for {sheet}.{header}: {canon_table}.{canon_col} "
                f"requires class {expected_class!r}, got {col_class!r}"
            )

        parsed[(sheet, header)] = {
            "canonical_table": canon_table,
            "canonical_column": canon_col,
            "column_class": col_class,
        }

    return parsed


def resolve_mapping(
    inspect_report: dict[str, Any],
    aliases_path: Path,
    fixture_mapping_path: Path,
    user_mapping_path: Path | None = None,
) -> dict[str, Any]:
    """Resolve workbook columns via fixture -> exact normalized alias -> user overlay."""
    sheets = _extract_sheets(inspect_report)
    fixture_mapping = load_fixture_mapping(fixture_mapping_path)
    aliases = load_aliases(aliases_path)

    mapped_entries: dict[tuple[str, str], dict[str, Any]] = {}
    unmapped_entries: list[dict[str, Any]] = []
    ignored_sheets: list[str] = []
    ignored_columns: list[dict[str, Any]] = []
    ordered_keys: list[tuple[str, str, int]] = []

    if _matches_fixture(sheets, fixture_mapping):
        strategy = "fixture"
        ignored_cfg = fixture_mapping.get("ignored_sheets", {})
        sheets_cfg = fixture_mapping["sheets"]
        for sheet in sheets:
            s_name = sheet["name"]
            if s_name in ignored_cfg:
                ignored_sheets.append(s_name)
                continue
            s_cfg = sheets_cfg[s_name]
            canon_table = s_cfg["canonical_table"]
            for col in sheet["columns"]:
                ordered_keys.append((s_name, col, sheet["row_count"]))
                col_cfg = s_cfg["columns"][col]
                mapped_entries[(s_name, col)] = {
                    "sheet": s_name,
                    "header": col,
                    "canonical_table": canon_table,
                    "canonical_column": col_cfg["canonical_column"],
                    "column_class": col_cfg["column_class"],
                    "source": "fixture",
                }
    else:
        strategy = "alias"
        for sheet in sheets:
            s_name = sheet["name"]
            norm_s = normalize_header(s_name)
            if s_name in aliases["ignored_sheets"] or norm_s in aliases["ignored_sheets"]:
                ignored_sheets.append(s_name)
                continue

            sheet_table = _infer_sheet_table(sheet, aliases)
            for col in sheet["columns"]:
                ordered_keys.append((s_name, col, sheet["row_count"]))
                norm_col = normalize_header(col)
                if norm_col in aliases["hard_drop_aliases"]:
                    mapped_entries[(s_name, col)] = {
                        "sheet": s_name,
                        "header": col,
                        "canonical_table": None,
                        "canonical_column": aliases["hard_drop_aliases"][norm_col],
                        "column_class": ColumnClass.HARD_DROP.value,
                        "source": "alias",
                    }
                    continue

                if sheet_table and norm_col in aliases["table_aliases"].get(sheet_table, {}):
                    canon_col = aliases["table_aliases"][sheet_table][norm_col]
                    spec = CANONICAL_TABLES[sheet_table].columns[canon_col]
                    mapped_entries[(s_name, col)] = {
                        "sheet": s_name,
                        "header": col,
                        "canonical_table": sheet_table,
                        "canonical_column": canon_col,
                        "column_class": spec.column_class,
                        "source": "alias",
                    }
                    continue

                if norm_col in aliases["global_aliases"]:
                    target = aliases["global_aliases"][norm_col]
                    t_name = target["canonical_table"]
                    c_name = target["canonical_column"]
                    spec = CANONICAL_TABLES[t_name].columns[c_name]
                    mapped_entries[(s_name, col)] = {
                        "sheet": s_name,
                        "header": col,
                        "canonical_table": t_name,
                        "canonical_column": c_name,
                        "column_class": spec.column_class,
                        "source": "alias",
                    }
                    continue

    # Stage 3: user mapping overlay
    user_overrides: dict[tuple[str, str], dict[str, str]] = {}
    if user_mapping_path is not None:
        user_overrides = _parse_user_mapping(user_mapping_path)
        norm_user_overrides = {
            (sheet, normalize_header(hdr)): val
            for (sheet, hdr), val in user_overrides.items()
        }
        known_sheet_headers = {(s, c) for s, c, _ in ordered_keys}
        for (s_name, col), val in user_overrides.items():
            if (s_name, col) not in known_sheet_headers:
                continue
            existing = mapped_entries.get((s_name, col))
            if (
                existing is not None
                and existing["column_class"] == ColumnClass.HARD_DROP.value
                and val["column_class"] != ColumnClass.HARD_DROP.value
            ):
                raise MappingError(
                    f"Cannot override hard_drop column {s_name}.{col} to {val['column_class']!r}"
                )

        for s_name, col, row_count in ordered_keys:
            override = user_overrides.get((s_name, col))
            if override is None:
                override = norm_user_overrides.get((s_name, normalize_header(col)))
            if override is None:
                continue
            existing = mapped_entries.get((s_name, col))
            if (
                existing is not None
                and existing["column_class"] == ColumnClass.HARD_DROP.value
                and override["column_class"] != ColumnClass.HARD_DROP.value
            ):
                raise MappingError(
                    f"Cannot override hard_drop column {s_name}.{col} to {override['column_class']!r}"
                )

            if override["column_class"] == "ignore":
                mapped_entries.pop((s_name, col), None)
                ignored_columns.append(
                    {"sheet": s_name, "header": col, "row_count": row_count, "source": "user"}
                )
            else:
                mapped_entries[(s_name, col)] = {
                    "sheet": s_name,
                    "header": col,
                    "canonical_table": override["canonical_table"] or None,
                    "canonical_column": override["canonical_column"],
                    "column_class": override["column_class"],
                    "source": "user",
                }

    ignored_keys = {(item["sheet"], item["header"]) for item in ignored_columns}
    mapped_list: list[dict[str, Any]] = []
    for s_name, col, row_count in ordered_keys:
        key = (s_name, col)
        if key in mapped_entries:
            mapped_list.append(mapped_entries[key])
        elif key not in ignored_keys:
            unmapped_entries.append(
                {
                    "sheet": s_name,
                    "header": col,
                    "row_count": row_count,
                }
            )

    return {
        "strategy": strategy,
        "mapped": mapped_list,
        "unmapped": unmapped_entries,
        "ignored_sheets": ignored_sheets,
        "ignored_columns": ignored_columns,
        "mapped_count": len(mapped_list),
        "unmapped_count": len(unmapped_entries),
    }


def write_mapping_template(unmapped: list[dict[str, Any]], out_path: Path) -> None:
    """Write a deterministic JSON mapping template for unmapped columns."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "instructions": (
            "Fill canonical_table, canonical_column, and column_class "
            "(hard_drop, identifier, audit_only, aggregate_only, feature, ignore). "
            "Leave empty to drop as unknown."
        ),
        "mappings": [
            {
                "sheet": str(item["sheet"]),
                "header": str(item["header"]),
                "row_count": int(item.get("row_count", 0)),
                "canonical_table": str(item.get("canonical_table", "")),
                "canonical_column": str(item.get("canonical_column", "")),
                "column_class": str(item.get("column_class", "")),
            }
            for item in unmapped
        ],
    }
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
