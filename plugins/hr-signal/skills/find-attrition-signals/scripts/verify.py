"""Recompute find-attrition-signals results from the pseudonymized tables and check the model's work.

    python3 verify.py --run <run folder> [--previous <earlier summary.json>]
    python3 verify.py --run <run folder> --report [--input <workbook.xlsx>] [--previous <earlier summary.json>]

The rules are those of references/indicators.md; the constants below must match that document (a unit test
checks it). The first form compares <run>/calc.csv, written by the model, with the recomputed values cell by
cell and prints one line per difference. The second form also checks that every number in <run>/report.md is a
number of the summary, and that no employee number (from private/id_map.csv) or name (from --input) appears in
any file outside private/.

Writes <run>/verify.txt (what was printed) and <run>/summary.json (figures for the report and the dashboard;
"verified" is true only when calc.csv matches).

Exit codes: 0 no difference, 2 bad input, 4 identifier found, 5 differences (calc.csv or report).
"""

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# Settings: keep in step with references/indicators.md (tests/test_verify.py parses that table).
SETTINGS = {
    "rating_drop_grades": 1,
    "held_window_months": 12,
    "stagnation_months": 25,
    "pay_ratio_below": 0.95,
    "overtime_recent_months": 3,
    "overtime_earlier_months": 6,
    "overtime_increase_hours": 2.0,
    "overtime_increase_pct": 30,
    "high_share_of_judged": 0.75,
    "high_cap_pct": 10,
    "scope_contract_days": 90,
    "talent_ratings": "A,S",
    "talent_raise_below_pct": 3,
    "absence_window_months": 6,
    "absence_days": 1,
    "flag_cap_pct": 50,
    "warn_change_pp": 5,
    "early_tenure_months": 12,
}
RANK = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}
DIMENSIONS = ("rating", "growth", "pay", "workload")
CALC_HEADER = ["pid", "team", "scope", "rating", "growth", "pay", "workload", "judged", "fired",
               "risk_grade", "grade", "labels"]
LABEL_TALENT, LABEL_ABSENCE = "보상 점검 대상", "근태 확인"


class BadInput(Exception):
    pass


def d(s):
    return dt.date.fromisoformat(s) if s else None


def num(s):
    """Exact value of a decimal string, so that a value on a threshold is never moved by float rounding."""
    return Fraction(s) if s not in ("", None) else None


def months(a, b):
    """Whole months from date a to date b."""
    return (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)


def month_keys(ref, n):
    """The reference month and the n-1 months before it, newest first, as YYYY-MM."""
    y, m, out = ref.year, ref.month, []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def cycle_start(cycle):
    """Start date of a review cycle named YYYY-H1/H2, YYYY-Q1..Q4 or YYYY; None if the name is not one of these."""
    m = re.fullmatch(r"(\d{4})(?:-(H[12]|Q[1-4]))?", cycle.strip())
    if not m:
        return None
    y, part = int(m.group(1)), m.group(2)
    month = {None: 1, "H1": 1, "H2": 7, "Q1": 1, "Q2": 4, "Q3": 7, "Q4": 10}[part]
    return dt.date(y, month, 1)


def fmt(x):
    if isinstance(x, float):
        return f"{x:.6f}".rstrip("0").rstrip(".")
    return str(x)


def read_csv(path):
    if not path.exists():
        return None
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_run(run):
    tdir = run / "tables"
    if not (tdir / "manifest.json").exists():
        raise BadInput(f"{tdir / 'manifest.json'} not found; run preprocess.py apply first")
    manifest = json.loads((tdir / "manifest.json").read_text(encoding="utf-8"))
    tables = {}
    for name in ("people", "reviews", "promotion_actions", "promotion_reviews", "pay", "raises", "overtime", "exits"):
        tables[name] = read_csv(tdir / f"{name}.csv")
    if tables["people"] is None:
        raise BadInput("tables/people.csv not found")
    return manifest, tables


def by_pid(rows):
    out = defaultdict(list)
    for r in rows or []:
        out[r["pid"]].append(r)
    return out


# ---------------------------------------------------------------- the rules

def compute(manifest, tables):
    """Return (calc rows in pid order, details per pid for the summary)."""
    S = SETTINGS
    ref = d(manifest["reference_date"])
    unmapped = {u["field"] for u in manifest.get("unmapped", [])}
    grades_possible = manifest.get("grades_possible", True)
    people = sorted(tables["people"], key=lambda r: r["pid"])
    reviews, pacts, previews = by_pid(tables["reviews"]), by_pid(tables["promotion_actions"]), by_pid(tables["promotion_reviews"])
    pay, raises, ot = by_pid(tables["pay"]), by_pid(tables["raises"]), by_pid(tables["overtime"])

    cycles = sorted({cycle_start(r["cycle"]) for r in tables["reviews"] or []
                     if r.get("status") == "확정" and r.get("finalized_at") and d(r["finalized_at"]) <= ref
                     and cycle_start(r["cycle"])})
    keys = month_keys(ref, S["overtime_recent_months"] + S["overtime_earlier_months"])
    recent, earlier = set(keys[:S["overtime_recent_months"]]), set(keys[S["overtime_recent_months"]:])
    first_earlier = dt.date(int(keys[-1][:4]), int(keys[-1][5:]), 1)
    absence_months = set(month_keys(ref, S["absence_window_months"]))

    detail, calc = {}, []
    for p in people:
        e = p["pid"]
        hire = d(p["hire_date"])
        out_of_scope = p.get("employment_status") == "휴직"
        ced = d(p.get("contract_end_date", ""))
        if ced and ref < ced <= ref + dt.timedelta(days=S["scope_contract_days"]):
            out_of_scope = True
        if out_of_scope:
            calc.append({"pid": e, "team": p["team"], "scope": "대상 아님", **{k: "" for k in CALC_HEADER[3:]}})
            detail[e] = {"scope": False, "team": p["team"]}
            continue

        # rating: last two finalized reviews
        rv = [r for r in sorted(reviews[e], key=lambda r: r["cycle"])
              if r["status"] == "확정" and r["finalized_at"] and d(r["finalized_at"]) <= ref and r["final_rating"] in RANK]
        if len(rv) >= 2:
            drop = RANK[rv[-2]["final_rating"]] - RANK[rv[-1]["final_rating"]]
            rating = "1" if drop >= S["rating_drop_grades"] else "0"
        else:
            drop = None
            done = [c for c in cycles if c >= hire]
            rating = "LOST" if len(done) >= 2 else "NA"
        latest_rating = rv[-1]["final_rating"] if rv else ""

        # growth: promotion held within the window, or months since the last promotion (or hire)
        held = any(r["result"] == "보류" and r["decided_at"] and d(r["decided_at"]) <= ref
                   and months(d(r["decided_at"]), ref) < S["held_window_months"] for r in previews[e])
        promos = [d(r["effective_date"]) for r in pacts[e] if r["effective_date"] and d(r["effective_date"]) <= ref]
        since = max(promos) if promos else hire
        since_months = months(since, ref)
        growth = "1" if held or since_months >= S["stagnation_months"] else "0"

        # pay: the row in force on the reference date
        in_force = [r for r in pay[e] if r["effective_from"] and d(r["effective_from"]) <= ref
                    and (not r["effective_to"] or d(r["effective_to"]) >= ref)
                    and r["base"] and r["band_min"] and r["band_max"]]
        if in_force:
            r = max(in_force, key=lambda r: r["effective_from"])
            ratio = num(r["base"]) / ((num(r["band_min"]) + num(r["band_max"])) / 2)
            pay_v = "1" if ratio < Fraction(str(S["pay_ratio_below"])) else "0"
        else:
            ratio, pay_v = None, "LOST"

        # workload: overtime of the recent months against the earlier months
        o3 = [num(r["overtime_hours"]) for r in ot[e] if r["month"] in recent and r.get("overtime_hours", "") != ""]
        o6 = [num(r["overtime_hours"]) for r in ot[e] if r["month"] in earlier and r.get("overtime_hours", "") != ""]
        diff = None
        if hire <= first_earlier and (len(o3) < 2 or len(o6) < 3):
            work = "LOST"
        elif o3 and o6:
            a, b = sum(o3) / len(o3), sum(o6) / len(o6)
            diff = a - b
            hit = diff >= Fraction(str(S["overtime_increase_hours"])) and (b == 0 or diff / b * 100 >= S["overtime_increase_pct"])
            work = "1" if hit else "0"
        else:
            work = "NA"

        dims = {"rating": rating, "growth": growth, "pay": pay_v, "workload": work}
        judged = [k for k, v in dims.items() if v in ("0", "1")]
        fired = [k for k, v in dims.items() if v == "1"]

        # labels
        rz = [r for r in sorted(raises[e], key=lambda r: r["effective_from"]) if r["change_pct"] != ""
              and r["effective_from"] and d(r["effective_from"]) <= ref]
        last_raise = num(rz[-1]["change_pct"]) if rz else None
        talent = (latest_rating in S["talent_ratings"].split(",") and last_raise is not None
                  and last_raise < S["talent_raise_below_pct"])
        absent = sum(num(r["absent_days"]) or 0 for r in ot[e] if r["month"] in absence_months and r.get("absent_days", "") != "")
        labels = [x for x, on in ((LABEL_TALENT, talent), (LABEL_ABSENCE, absent >= S["absence_days"])) if on]

        detail[e] = {"scope": True, "team": p["team"], "dims": dims, "judged": len(judged), "fired": len(fired),
                     "share": len(fired) / len(judged) if judged else None, "drop": drop, "held": held,
                     "since_months": since_months, "ratio": ratio, "diff": diff, "labels": labels,
                     "early": months(hire, ref) < S["early_tenure_months"]}
        calc.append({"pid": e, "team": p["team"], "scope": "대상", **dims, "judged": str(len(judged)),
                     "fired": str(len(fired)), "risk_grade": "", "grade": "", "labels": ";".join(labels)})

    # grades
    in_scope = [r for r in calc if r["scope"] == "대상"]
    if grades_possible:
        for r in in_scope:
            x = detail[r["pid"]]
            if "LOST" in x["dims"].values() or x["judged"] == 0:
                r["risk_grade"] = "미정"
            elif x["share"] >= S["high_share_of_judged"]:
                r["risk_grade"] = "상"
            else:
                r["risk_grade"] = "중" if x["fired"] else "하"
        cap = int(len(in_scope) * S["high_cap_pct"] / 100)
        high = sorted((r for r in in_scope if r["risk_grade"] == "상"),
                      key=lambda r: (-detail[r["pid"]]["share"], -detail[r["pid"]]["fired"], r["pid"]))
        for r in high[cap:]:
            r["risk_grade"] = "중"
        tie = 0
        if len(high) > cap and cap > 0:
            edge = (detail[high[cap - 1]["pid"]]["share"], detail[high[cap - 1]["pid"]]["fired"])
            tie = sum(1 for r in high if (detail[r["pid"]]["share"], detail[r["pid"]]["fired"]) == edge)
        for r in in_scope:
            r["grade"] = "중" if r["risk_grade"] == "하" and LABEL_TALENT in r["labels"] else r["risk_grade"]
    else:
        cap, high, tie = 0, [], 0
    meta = {"cap": cap, "high_before_cap": len(high), "tied_at_cap": tie, "grades_possible": grades_possible,
            "unmapped": sorted(unmapped)}
    return calc, detail, meta


# ---------------------------------------------------------------- summary

def pct(a, b):
    return round(100 * a / b, 1) if b else None


def summarize(manifest, tables, calc, detail, meta, previous=None):
    S = SETTINGS
    rows = {r["pid"]: r for r in calc}
    in_scope = [r for r in calc if r["scope"] == "대상"]
    graded = Counter(r["grade"] for r in in_scope)
    s = {
        "reference_date": manifest["reference_date"],
        "people": len(calc),
        "not_in_scope": len(calc) - len(in_scope),
        "in_scope": len(in_scope),
        "grades_possible": meta["grades_possible"],
        "grades": {g: graded.get(g, 0) for g in ("상", "중", "하", "미정")},
        "risk_grades": {g: sum(1 for r in in_scope if r["risk_grade"] == g) for g in ("상", "중", "하", "미정")},
        "lifted_by_talent": sum(1 for r in in_scope if r["grade"] == "중" and r["risk_grade"] == "하"),
        "high_cap": meta["cap"], "high_before_cap": meta["high_before_cap"], "tied_at_cap": meta["tied_at_cap"],
        "labels": {LABEL_TALENT: sum(LABEL_TALENT in r["labels"] for r in in_scope),
                   LABEL_ABSENCE: sum(LABEL_ABSENCE in r["labels"] for r in in_scope)},
        "early_tenure": sum(1 for e, x in detail.items() if x["scope"] and x["early"]),
        "unmapped": meta["unmapped"],
        "rows_cut_after_reference_date": manifest.get("rows_cut_after_reference_date", {}),
    }
    s["labels"]["both"] = sum(LABEL_TALENT in r["labels"] and LABEL_ABSENCE in r["labels"] for r in in_scope)
    teams = defaultdict(Counter)
    for r in calc:
        t = teams[r["team"]]
        t["people"] += 1
        if r["scope"] != "대상":
            t["not_in_scope"] += 1
            continue
        t["in_scope"] += 1
        t[r["grade"] or "none"] += 1
        for lab in r["labels"].split(";") if r["labels"] else []:
            t[lab] += 1
    s["teams"] = {k: {f: v.get(f, 0) for f in ("people", "not_in_scope", "in_scope", "상", "중", "하", "미정", LABEL_TALENT, LABEL_ABSENCE)}
                  for k, v in sorted(teams.items())}

    # indicators: share caught among the people judged on it, and where the threshold sits
    scope = [x for x in detail.values() if x["scope"]]
    def share(pred, base):
        n = len(base)
        k = sum(1 for x in base if pred(x))
        return {"caught": k, "judged": n, "share_pct": pct(k, n)}
    ind = {
        "rating_drop": share(lambda x: x["dims"]["rating"] == "1", [x for x in scope if x["dims"]["rating"] in ("0", "1")]),
        "promotion_held": share(lambda x: x["held"], scope),
        "stagnation": share(lambda x: x["since_months"] >= S["stagnation_months"], scope),
        "pay_position": share(lambda x: x["dims"]["pay"] == "1", [x for x in scope if x["ratio"] is not None]),
        "overtime_increase": share(lambda x: x["dims"]["workload"] == "1", [x for x in scope if x["diff"] is not None]),
    }
    def below(values, t):
        t = Fraction(str(t))
        return pct(sum(1 for v in values if v < t), len(values))
    ind["stagnation"]["threshold_percentile"] = below([x["since_months"] for x in scope], S["stagnation_months"])
    ind["pay_position"]["threshold_percentile"] = below([x["ratio"] for x in scope if x["ratio"] is not None], S["pay_ratio_below"])
    ind["overtime_increase"]["threshold_percentile"] = below([x["diff"] for x in scope if x["diff"] is not None], S["overtime_increase_hours"])
    s["indicators"] = ind
    warnings = []
    if previous:
        for k, v in ind.items():
            old = previous.get("indicators", {}).get(k, {}).get("share_pct")
            if old is not None and v["share_pct"] is not None and abs(v["share_pct"] - old) >= S["warn_change_pp"]:
                warnings.append(f"{k}: {old}% -> {v['share_pct']}%")
        s["previous_run"] = previous.get("reference_date")
    else:
        s["previous_run"] = None
    s["indicator_warnings"] = warnings

    # check against exit records
    exits = {r["pid"]: r for r in tables["exits"] or []}
    if exits and meta["grades_possible"]:
        vol = {e for e, r in exits.items() if r.get("left_180d") == "1" and r.get("left_type") == "자발적"}
        other = {e for e, r in exits.items() if r.get("left_180d") == "1" and r.get("left_type") != "자발적"}
        ev = [r for r in in_scope if r["pid"] not in other and r["grade"] != "미정"]
        nv = sum(r["pid"] in vol for r in ev)
        hi = [r for r in ev if r["grade"] == "상"]
        flagged = [r for r in ev if r["grade"] in ("상", "중")]
        flagged_risk = [r for r in ev if r["risk_grade"] in ("상", "중")]
        rate = nv / len(ev) if ev else 0
        hi_rate = sum(r["pid"] in vol for r in hi) / len(hi) if hi else 0
        s["check"] = {
            "evaluated": len(ev), "left_other_reason": sum(1 for r in in_scope if r["pid"] in other),
            "voluntary_leavers": nv, "leave_rate_pct": pct(nv, len(ev)),
            "leavers_by_grade": {g: sum(1 for r in ev if r["grade"] == g and r["pid"] in vol) for g in ("상", "중", "하")},
            "people_by_grade": {g: sum(1 for r in ev if r["grade"] == g) for g in ("상", "중", "하")},
            "high_leave_rate_pct": pct(sum(r["pid"] in vol for r in hi), len(hi)),
            "lift": round(hi_rate / rate, 2) if rate else None,
            "recall": sum(r["pid"] in vol for r in flagged), "recall_pct": pct(sum(r["pid"] in vol for r in flagged), nv),
            "flagged_risk": len(flagged_risk), "flagged_risk_pct": pct(len(flagged_risk), len(ev)),
            "flagged_all": len(flagged), "flagged_all_pct": pct(len(flagged), len(ev)),
            "over_cap": pct(len(flagged_risk), len(ev)) > S["flag_cap_pct"] if ev else False,
            "missed_leavers": sum(1 for r in ev if r["grade"] == "하" and r["pid"] in vol),
            "high_stayers": sum(1 for r in hi if r["pid"] not in vol),
        }
    else:
        s["check"] = None
    return s


# ---------------------------------------------------------------- checks

def compare(expected, path):
    got = read_csv(path)
    if got is None:
        raise BadInput(f"{path} not found; write calc.csv first")
    with open(path, encoding="utf-8", newline="") as f:
        header = next(csv.reader(f), [])
    diffs = []
    if b"\r" in path.read_bytes():
        diffs.append("line ends must be \\n, found \\r\\n (csv.writer(f, lineterminator=\"\\n\"))")
    if header != CALC_HEADER:
        diffs.append(f"header expected {','.join(CALC_HEADER)} got {','.join(header)}")
        return diffs
    want = {r["pid"]: r for r in expected}
    have = {}
    for r in got:
        if r["pid"] in have:
            diffs.append(f"{r['pid']} row appears twice")
        have[r["pid"]] = r
    for pid in sorted(set(want) - set(have)):
        diffs.append(f"{pid} row missing")
    for pid in sorted(set(have) - set(want)):
        diffs.append(f"{pid} row not expected")
    for pid in sorted(set(want) & set(have)):
        for col in CALC_HEADER[1:]:
            if (have[pid].get(col) or "") != want[pid][col]:
                diffs.append(f"{pid} {col} expected {want[pid][col] or '(empty)'} got {have[pid].get(col) or '(empty)'}")
    if [r["pid"] for r in got] != sorted(have):
        diffs.append("rows are not in pid order")
    return diffs


def allowed_numbers(summary):
    vals = set()
    def walk(x):
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, (int, float)):
            vals.add(round(float(x), 2))
        elif isinstance(x, dict):
            for k, v in x.items():
                if k != "calc_sha256":  # a hash is not a figure
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            for m in re.findall(r"\d+(?:\.\d+)?", x):
                vals.add(round(float(m), 2))
    walk(summary)
    walk(SETTINGS)
    vals.update(float(i) for i in range(0, 11))
    vals.update({90.0, 180.0, 100.0})
    return vals


def check_report(run, summary):
    path = run / "report.md"
    if not path.exists():
        raise BadInput(f"{path} not found")
    text = path.read_text(encoding="utf-8")
    # Dates, months and pseudonyms are not figures.
    text_wo_dates = re.sub(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|\bP-\d+", " ", text)
    allowed = allowed_numbers(summary)
    bad = []
    for m in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?", text_wo_dates):
        v = round(float(m.group()), 2)
        if v not in allowed:
            bad.append(m.group())
    return [f"report number not in the summary: {b}" for b in sorted(set(bad), key=float)]


def scan_identifiers(run, workbook=None):
    ids = set()
    idmap = read_csv(run / "private" / "id_map.csv") or []
    ids = {r["employee_number"] for r in idmap if r.get("employee_number")}
    names = set()
    if workbook:
        import xlsx_read
        import preprocess
        for sheet, rows in xlsx_read.load(workbook).items():
            for col in xlsx_read.columns(rows):
                if preprocess.norm(col) in {"name", "이름", "성명", "fullname"}:
                    names.update(r[col] for r in rows if len(r[col]) >= 2)
    found = []
    for p in sorted(run.rglob("*")):
        if not p.is_file() or "private" in p.relative_to(run).parts:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        tokens = set(re.findall(r"[\w.]+", text))
        if ids & tokens:
            found.append(f"{p.relative_to(run)}: employee number")
        if any(n in text for n in names):
            found.append(f"{p.relative_to(run)}: name")
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--input")
    ap.add_argument("--previous")
    args = ap.parse_args(argv)
    run = Path(args.run)
    lines = []
    try:
        if args.input and not Path(args.input).is_file():
            raise BadInput(f"no such workbook: {args.input} (a relative path is read from the current folder)")
        manifest, tables = load_run(run)
        previous = json.loads(Path(args.previous).read_text(encoding="utf-8")) if args.previous else None
        calc, detail, meta = compute(manifest, tables)
        diffs = compare(calc, run / "calc.csv")
        summary = summarize(manifest, tables, calc, detail, meta, previous)
        summary["verified"] = not diffs
        # The dashboard refuses a calc.csv that changed after this check.
        summary["calc_sha256"] = hashlib.sha256((run / "calc.csv").read_bytes()).hexdigest()
        lines += diffs
        lines.append(f"calc.csv: {len(diffs)} differences")
        code = 5 if diffs else 0
        if args.report and not diffs:
            rep = check_report(run, summary)
            lines += rep
            lines.append(f"report.md: {len(rep)} numbers not in the summary")
            code = 5 if rep else 0
            leaks = scan_identifiers(run, args.input)
            lines += leaks
            lines.append(f"identifiers: {len(leaks)} files")
            if leaks:
                code = 4
        (run / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except BadInput as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2
    lines.append(f"summary: {run / 'summary.json'} (verified: {str(not diffs).lower()})")
    text = "\n".join(lines) + "\n"
    (run / "verify.txt").write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
