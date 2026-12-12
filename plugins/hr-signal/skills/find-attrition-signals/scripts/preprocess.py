"""Preprocess an HR workbook for find-attrition-signals: show its schema, then apply a column mapping.

    python3 preprocess.py schema --input <workbook.xlsx>
    python3 preprocess.py apply --input <workbook.xlsx> --mapping <mapping.json> --out <output root> [--overwrite]

`schema` prints sheet names, column names and value kinds. Values of identifying and protected columns are
never printed. `apply` checks the mapping, drops rows dated after the reference date and people hired after it,
replaces employee numbers with pseudonyms (D-22), and writes the tables of the design (section 3) to
<output root>/<reference date>/tables/, with the pseudonym map in <output root>/<reference date>/private/.
This script moves and checks values; it never compares a value with an indicator threshold (D-01).

Exit codes: 0 done, 1 unexpected error, 2 input refused (message on stderr).
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xlsx_read  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parents[3]

# Column names whose values never leave this script, compared after lower-casing and removing spaces.
IDENTIFIER_COLUMNS = {
    "name", "이름", "성명", "fullname", "email", "이메일", "phone", "mobile", "전화", "전화번호", "휴대폰",
    "employee_id", "employeeid", "emp_id", "employee_no", "사번", "직원번호", "resident_no", "주민번호",
    "주민등록번호", "address", "주소",
}
PROTECTED_COLUMNS = {
    "age", "나이", "sex", "gender", "성별", "birth_date", "birthdate", "생년월일", "nationality", "국적",
    "marital_status", "혼인", "혼인여부", "residence_district", "거주지", "education", "학력", "sick_days", "병가",
}
PROTECTED_SHEET_WORDS = ("survey", "설문")

# Table schema: field -> (kind, role). Roles: key, need (the table is useless without it), scoring (a missing
# one is recorded and the month gets no grades, D-09), optional (a missing one switches off a label or the scope
# rule and is recorded). Kinds: key, text, number, date, month.
TABLES = {
    "people": {"key": ("key", "key"), "division": ("text", "need"), "team": ("text", "need"),
               "hire_date": ("date", "need"), "employment_status": ("text", "optional"),
               "contract_end_date": ("date", "optional")},
    "reviews": {"key": ("key", "key"), "cycle": ("text", "scoring"), "status": ("text", "scoring"),
                "final_rating": ("text", "scoring"), "finalized_at": ("date", "scoring")},
    "promotion_actions": {"key": ("key", "key"), "effective_date": ("date", "scoring")},
    "promotion_reviews": {"key": ("key", "key"), "result": ("text", "scoring"), "decided_at": ("date", "scoring")},
    "pay": {"key": ("key", "key"), "effective_from": ("date", "scoring"), "effective_to": ("date", "scoring"),
            "base": ("number", "scoring"), "band_min": ("number", "scoring"), "band_max": ("number", "scoring")},
    "raises": {"key": ("key", "key"), "effective_from": ("date", "optional"), "change_pct": ("number", "optional")},
    "overtime": {"key": ("key", "key"), "month": ("month", "scoring"), "overtime_hours": ("number", "scoring"),
                 "absent_days": ("number", "optional")},
    "exits": {"key": ("key", "key"), "left_180d": ("number", "optional"), "left_type": ("text", "optional")},
}
OPTIONAL_TABLES = {"raises", "exits"}
# The field whose date decides whether a row is after the reference date.
CUT_FIELD = {"reviews": "finalized_at", "promotion_actions": "effective_date", "promotion_reviews": "decided_at",
             "pay": "effective_from", "raises": "effective_from", "overtime": "month"}
SORT_FIELD = {"people": None, "reviews": "cycle", "promotion_actions": "effective_date",
              "promotion_reviews": "decided_at", "pay": "effective_from", "raises": "effective_from",
              "overtime": "month", "exits": None}


class Refused(Exception):
    """Input the script will not process; exit code 2."""


def norm(name):
    return re.sub(r"\s+", "", str(name)).lower()


def column_class(sheet, column):
    """'identifier', 'protected' or 'plain'."""
    if any(w in norm(sheet) for w in PROTECTED_SHEET_WORDS):
        return "protected"
    n = norm(column)
    if n in IDENTIFIER_COLUMNS:
        return "identifier"
    if n in PROTECTED_COLUMNS:
        return "protected"
    return "plain"


# ---------------------------------------------------------------- schema view

DATE_NAME = re.compile(r"(date|_at$|_from$|_to$|일자|일$|as_of)", re.I)


def describe(column, values):
    vals = [v for v in values if v != ""]
    if not vals:
        return "empty"
    nums = [xlsx_read.to_number(v) for v in vals]
    if all(n is not None for n in nums):
        if DATE_NAME.search(column) and all(n.is_integer() and 1 <= n <= 109574 for n in nums):
            dates = sorted(xlsx_read.to_date(v) for v in vals)
            return f"date (Excel serial), {len(vals)} values, {dates[0]} to {dates[-1]}"
        return f"number, {len(vals)} values, min {fmt_number(min(nums))}, max {fmt_number(max(nums))}"
    distinct = sorted(set(vals))
    if all(re.fullmatch(r"\d{4}-\d{2}", v) for v in vals):
        return f"month text, {len(vals)} values, {distinct[0]} to {distinct[-1]}"
    if all(xlsx_read.to_date(v) for v in vals):
        dates = sorted(xlsx_read.to_date(v) for v in vals)
        return f"date text, {len(vals)} values, {dates[0]} to {dates[-1]}"
    # Print the values only for a category: few distinct values, each used by two rows or more on average.
    # A short list of names under an unrecognized header stays hidden.
    if len(distinct) <= 20 and len(distinct) * 2 <= len(vals):
        return f"text, {len(vals)} values: " + ", ".join(distinct)
    return f"text, {len(vals)} values, {len(distinct)} distinct"


def schema(path):
    book = xlsx_read.load(path)
    lines = []
    for sheet, rows in book.items():
        lines.append(f"## {sheet} ({len(rows)} rows)")
        for col in xlsx_read.columns(rows):
            cls = column_class(sheet, col)
            if cls == "identifier":
                lines.append(f"- {col}: identifier, values withheld")
            elif cls == "protected":
                lines.append(f"- {col}: protected, values withheld")
            else:
                lines.append(f"- {col}: {describe(col, [r[col] for r in rows])}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- mapping check

def check_mapping(book, mapping):
    """Return (tables to build, unmapped fields as 'table.field' with their role). Raise Refused on errors."""
    if not isinstance(mapping, dict) or "tables" not in mapping or "reference_date" not in mapping:
        raise Refused("mapping.json needs 'reference_date' and 'tables'")
    unknown = set(mapping["tables"]) - set(TABLES)
    if unknown:
        raise Refused(f"unknown tables in mapping: {', '.join(sorted(unknown))}")
    if "people" not in mapping["tables"]:
        raise Refused("the mapping must map the table 'people'")
    plan, unmapped = {}, []
    for table, spec in TABLES.items():
        m = mapping["tables"].get(table)
        if m is None:
            if table in OPTIONAL_TABLES:
                unmapped.append((f"{table}.*", "optional"))
            else:
                unmapped.extend((f"{table}.{f}", role) for f, (kind, role) in spec.items() if role != "key")
            continue
        sheet = m.get("sheet")
        if sheet not in book:
            raise Refused(f"table '{table}': sheet '{sheet}' is not in the workbook")
        cols = set(xlsx_read.columns(book[sheet]))
        fields = m.get("fields", {})
        extra = set(fields) - set(spec)
        if extra:
            raise Refused(f"table '{table}': unknown fields {', '.join(sorted(extra))}")
        for field, (kind, role) in spec.items():
            col = fields.get(field)
            if col is None:
                if role in ("key", "need"):
                    raise Refused(f"table '{table}': field '{field}' must be mapped")
                unmapped.append((f"{table}.{field}", role))
                continue
            if col not in cols:
                raise Refused(f"table '{table}': column '{col}' is not in sheet '{sheet}'")
            cls = column_class(sheet, col)
            if kind == "key" and cls != "identifier":
                raise Refused(f"table '{table}': the key must be the employee-number column, not '{col}'")
            if kind != "key" and cls != "plain":
                raise Refused(f"table '{table}': field '{field}' may not use the {cls} column '{col}'")
            bad = [v for v in (r[col] for r in book[sheet]) if v != "" and not fits(kind, v)]
            if bad:
                raise Refused(f"table '{table}': column '{col}' has {len(bad)} values that are not of kind {kind}")
        for col, value in (m.get("where") or {}).items():
            if col not in cols:
                raise Refused(f"table '{table}': filter column '{col}' is not in sheet '{sheet}'")
            if column_class(sheet, col) != "plain":
                raise Refused(f"table '{table}': filter column '{col}' is identifying or protected")
            if not any(r[col] == value for r in book[sheet]):
                raise Refused(f"table '{table}': no row has {col} = {value!r}")
        plan[table] = m
    return plan, unmapped


def fits(kind, value):
    if kind in ("key", "text"):
        return True
    if kind == "number":
        return xlsx_read.to_number(value) is not None
    if kind == "date":
        return xlsx_read.to_date(value) is not None
    if kind == "month":
        return re.fullmatch(r"\d{4}-\d{2}", value) is not None
    return False


def reference_date(book, mapping):
    ref = mapping["reference_date"]
    if isinstance(ref, str):
        d = xlsx_read.to_date(ref)
        if d is None:
            raise Refused(f"reference_date '{ref}' is not a date (YYYY-MM-DD)")
        return d, "mapping value"
    if isinstance(ref, dict) and ref.get("sheet") in book and ref.get("column"):
        sheet, col = ref["sheet"], ref["column"]
        if col not in xlsx_read.columns(book[sheet]):
            raise Refused(f"reference_date: column '{col}' is not in sheet '{sheet}'")
        found = {xlsx_read.to_date(r[col]) for r in book[sheet] if r[col] != ""}
        if len(found) != 1 or None in found:
            raise Refused(f"reference_date: '{sheet}.{col}' must hold exactly one date, found {len(found)}")
        return found.pop(), f"{sheet}.{col}"
    raise Refused("reference_date must be 'YYYY-MM-DD' or {\"sheet\": ..., \"column\": ...}")


# ---------------------------------------------------------------- build

def norm_key(value):
    """Employee numbers may come as text or as numbers ('2026001' or '2026001.0')."""
    s = str(value).strip()
    n = xlsx_read.to_number(s)
    return str(int(n)) if n is not None and float(n).is_integer() and re.fullmatch(r"[\d.,]+", s) else s


def fmt_number(x):
    if x is None:
        return ""
    if float(x).is_integer():
        return str(int(x))
    return f"{x:.6f}".rstrip("0").rstrip(".")


def convert(kind, value):
    if value == "":
        return ""
    if kind == "date":
        return xlsx_read.to_date(value).isoformat()
    if kind == "number":
        return fmt_number(xlsx_read.to_number(value))
    return value


def pseudonyms(workbook_bytes, keys):
    """D-22: order people by sha256(workbook bytes + employee number), then number them P-001..."""
    base = hashlib.sha256(workbook_bytes).digest()
    order = sorted(keys, key=lambda k: hashlib.sha256(base + b"\0" + k.encode("utf-8")).hexdigest())
    width = max(3, len(str(len(order))))
    return {k: f"P-{i:0{width}d}" for i, k in enumerate(order, 1)}


def build(book, workbook_bytes, mapping):
    """Return (reference date, tables {name: (header, rows)}, id_map rows, manifest)."""
    plan, unmapped = check_mapping(book, mapping)
    ref, ref_source = reference_date(book, mapping)
    ref_month = ref.strftime("%Y-%m")
    people_m = plan["people"]
    pf = people_m["fields"]
    people_rows = book[people_m["sheet"]]
    keys, hired_after = [], 0
    for r in people_rows:
        hired = xlsx_read.to_date(r[pf["hire_date"]])
        if hired and hired > ref:
            hired_after += 1
            continue
        keys.append(norm_key(r[pf["key"]]))
    if len(set(keys)) != len(keys):
        raise Refused("table 'people': the employee-number column has duplicates")
    pid = pseudonyms(workbook_bytes, keys)
    tables, rows_cut, no_person = {}, {}, {}
    for table, m in plan.items():
        spec = TABLES[table]
        fields = [f for f in spec if f != "key" and m["fields"].get(f) is not None]
        header = ["pid"] + fields
        out, cut, orphan = [], 0, 0
        where = m.get("where") or {}
        for r in book[m["sheet"]]:
            if any(r[c] != v for c, v in where.items()):
                continue
            key = norm_key(r[m["fields"]["key"]])
            if key not in pid:
                orphan += 1
                continue
            row = {f: convert(spec[f][0], r[m["fields"][f]]) for f in fields}
            cf = CUT_FIELD.get(table)
            if cf in row and row[cf]:
                if (row[cf] > ref_month) if spec[cf][0] == "month" else (row[cf] > ref.isoformat()):
                    cut += 1
                    continue
            out.append([pid[key]] + [row[f] for f in fields])
        sf = SORT_FIELD[table]
        idx = header.index(sf) if sf in header else None
        out.sort(key=lambda row: (row[0], row[idx] if idx is not None else "", row))
        tables[table] = (header, out)
        rows_cut[table] = cut
        no_person[table] = orphan if table != "people" else hired_after
    id_map = sorted(([p, k] for k, p in pid.items()), key=lambda x: x[0])
    manifest = {
        "reference_date": ref.isoformat(),
        "reference_date_source": ref_source,
        "people": len(keys),
        "people_hired_after_reference_date": hired_after,
        "tables": {t: len(rows) for t, (h, rows) in sorted(tables.items())},
        "rows_cut_after_reference_date": dict(sorted(rows_cut.items())),
        "rows_without_a_person": {t: n for t, n in sorted(no_person.items()) if t != "people"},
        "unmapped": [{"field": f, "role": role} for f, role in unmapped],
        "grades_possible": not any(role == "scoring" for f, role in unmapped),
        "workbook_sha256": hashlib.sha256(workbook_bytes).hexdigest(),
    }
    return ref, tables, id_map, manifest


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def apply(input_path, mapping_path, out_root, overwrite=False):
    out_root = Path(out_root).resolve()
    if out_root == PLUGIN_ROOT or PLUGIN_ROOT in out_root.parents:
        raise Refused(f"the output location is inside the plugin folder ({PLUGIN_ROOT}); choose one outside it")
    try:
        mapping = json.loads(Path(mapping_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise Refused(f"cannot read the mapping: {e}")
    data = Path(input_path).read_bytes()
    book = xlsx_read.load(input_path)
    ref, tables, id_map, manifest = build(book, data, mapping)
    run = out_root / ref.isoformat()
    if (run / "tables").exists() and not overwrite:
        raise Refused(f"{run / 'tables'} already exists; pass --overwrite to replace the tables")
    (run / "tables").mkdir(parents=True, exist_ok=True)
    (run / "private").mkdir(parents=True, exist_ok=True)
    os.chmod(run / "private", 0o700)
    for name, (header, rows) in tables.items():
        write_csv(run / "tables" / f"{name}.csv", header, rows)
    for name in set(TABLES) - set(tables):
        stale = run / "tables" / f"{name}.csv"
        if stale.exists():
            stale.unlink()
    (run / "tables" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                                  encoding="utf-8")
    # Keep the mapping with the run, so a later reader knows which columns fed the tables.
    (run / "mapping.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_csv(run / "private" / "id_map.csv", ["pid", "employee_number"], id_map)
    os.chmod(run / "private" / "id_map.csv", 0o600)
    return run, manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("schema")
    s.add_argument("--input", required=True)
    a = sub.add_parser("apply")
    a.add_argument("--input", required=True)
    a.add_argument("--mapping", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    try:
        if not Path(args.input).is_file():
            raise Refused(f"no such file: {args.input}")
        if args.cmd == "schema":
            print(schema(args.input))
            return 0
        run, manifest = apply(args.input, args.mapping, args.out, args.overwrite)
        print(f"Run folder: {run}")
        print(f"Reference date: {manifest['reference_date']} (from {manifest['reference_date_source']})")
        print(f"People: {manifest['people']} (hired after the reference date, left out: "
              f"{manifest['people_hired_after_reference_date']})")
        for t, n in manifest["tables"].items():
            print(f"Table {t}: {n} rows, {manifest['rows_cut_after_reference_date'].get(t, 0)} cut after the reference date")
        for u in manifest["unmapped"]:
            print(f"Unmapped: {u['field']} ({u['role']})")
        if not manifest["grades_possible"]:
            print("Note: a scoring field is unmapped; this month gets no grades (D-09)")
        return 0
    except Refused as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
