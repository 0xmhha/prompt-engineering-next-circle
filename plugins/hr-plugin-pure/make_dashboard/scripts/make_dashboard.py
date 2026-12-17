"""Build dashboard.html and dashboard_share.html from an hr-risk result workbook.

Usage:
    python3 make_dashboard.py --result 퇴직위험_결과_YYYYMM.xlsx [--source 원본.xlsx] [--out DIR]

The dashboard only shows what the result workbook already holds. It never
re-scores anyone: filters narrow the rows on screen and nothing else. The
optional source workbook adds department-level context (heatmap, monthly
overtime trend, company averages). If its reference date differs from the
result's, nothing is written and the script exits with status 2.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from xlsx_read import read_workbook

EXCEL_EPOCH = dt.date(1899, 12, 30)
RECENT_MONTHS = 3
TIERS = ("상", "중", "하")
SIGNALS = ("초과근무 증가", "평가 하락", "짧은 근속", "인상률 정체")
LOW_RATINGS = frozenset({"C", "D"})
SHEET_EMPLOYEES = "직원별_위험"
SHEET_ORGS = "조직별_위험"
SHEET_MEMO = "분석메모"
DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
FILE_YM_RE = re.compile(r"_(\d{4})(\d{2})\.xlsx$")
ANON_ID_RE = re.compile(r"\bE\d{3}\b")
EXIT_DATE_MISMATCH = 2
EXIT_BAD_INPUT = 3
SCORE_NOTICE = "위험 점수는 퇴사 확률(%)이 아니라 HR이 먼저 확인할 순서입니다."
TEMPLATE = Path(__file__).with_name("template.html")
SHARE_TEMPLATE = Path(__file__).with_name("template_share.html")


class InputError(Exception):
    """The input workbook is missing a sheet or a value the dashboard needs."""


class DateMismatchError(Exception):
    """The result workbook and the source workbook are for different reference dates."""


def excel_date(value: str) -> dt.date:
    return EXCEL_EPOCH + dt.timedelta(days=int(float(value)))


def num(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def result_reference_date(memo: list[dict[str, str | None]], result_path: Path) -> dt.date | None:
    """Find the reference date in the 분석메모 sheet, else from the file name's YYYYMM."""
    for row in memo:
        text = row.get("내용") or ""
        if "기준일" in text:
            match = DATE_RE.search(text)
            if match:
                return dt.date(*map(int, match.groups()))
    match = FILE_YM_RE.search(result_path.name)
    return None if match is None else dt.date(int(match.group(1)), int(match.group(2)), 1)


def load_result(path: Path) -> dict:
    book = read_workbook(path)
    missing = [s for s in (SHEET_EMPLOYEES, SHEET_ORGS, SHEET_MEMO) if s not in book]
    if missing:
        raise InputError(f"결과 엑셀에 시트가 없습니다: {', '.join(missing)}")
    employees = [
        {
            "id": r.get("순번ID"),
            "division": r.get("본부"),
            "org": r.get("조직"),
            "score": num(r.get("위험점수")),
            "tier": r.get("등급"),
            "signals": {s: num(r.get(s)) for s in SIGNALS},
            "reason": r.get("판단 근거") or "",
        }
        for r in book[SHEET_EMPLOYEES]
    ]
    orgs = [
        {
            "org": r.get("조직"),
            "n": num(r.get("인원")),
            "counts": {t: num(r.get(t)) for t in TIERS},
            "high_ratio": num(r.get("상 비율")),
            "tier": r.get("조직 등급"),
            "signals": r.get("주요 신호") or "",
        }
        for r in book[SHEET_ORGS]
    ]
    memo = [{"step": r.get("단계") or "", "text": r.get("내용") or ""} for r in book[SHEET_MEMO]]
    return {"employees": employees, "orgs": orgs, "memo": memo, "ref_date": result_reference_date(book[SHEET_MEMO], path)}


def load_source(path: Path, ref_date: dt.date) -> dict:
    """Department context from the source workbook, using records up to the reference date only."""
    book = read_workbook(path)
    current = book.get("v_employees_current") or []
    if not current or not current[0].get("as_of"):
        raise InputError("원본에 v_employees_current 시트나 as_of 값이 없습니다")
    source_date = excel_date(current[0]["as_of"])
    if source_date != ref_date:
        raise DateMismatchError(f"기준일 불일치: 결과 엑셀 {ref_date}, 원본 {source_date}")
    org_of = {r["employee_id"]: r.get("org_unit_name") for r in current}
    tenure = defaultdict(list)
    for r in current:
        if (t := num(r.get("tenure_years"))) is not None:
            tenure[r.get("org_unit_name")].append(t)

    ref_month = ref_date.strftime("%Y-%m")
    monthly = defaultdict(lambda: defaultdict(list))
    for r in book.get("v_attendance_monthly") or []:
        month, emp = r.get("pay_month") or "", r.get("employee_id")
        if month <= ref_month and emp in org_of and (h := num(r.get("overtime_hours"))) is not None:
            monthly[org_of[emp]][month].append(h)
    months = sorted({m for per in monthly.values() for m in per})
    recent = months[-RECENT_MONTHS:]

    latest_rating: dict[str, tuple[float, str]] = {}
    for r in book.get("hr_performance_reviews") or []:
        done = num(r.get("finalized_at"))
        if done is None or excel_date(str(done)) > ref_date:
            continue
        emp = r.get("employee_id")
        if emp in org_of and (emp not in latest_rating or done > latest_rating[emp][0]):
            latest_rating[emp] = (done, r.get("final_rating") or "")

    latest_raise: dict[str, tuple[float, float]] = {}
    for r in book.get("hr_compensation_history") or []:
        start, pct = num(r.get("effective_from")), num(r.get("change_pct"))
        if r.get("change_reason") != "정기인상" or start is None or pct is None or excel_date(str(start)) > ref_date:
            continue
        emp = r.get("employee_id")
        if emp in org_of and (emp not in latest_raise or start > latest_raise[emp][0]):
            latest_raise[emp] = (start, pct)

    def mean(values: list[float]) -> float | None:
        return round(statistics.mean(values), 1) if values else None

    def org_metrics(members: set[str], org: str | None) -> dict:
        overtime = [h for o in ([org] if org else monthly) for m in recent for h in monthly[o].get(m, [])]
        ratings = [latest_rating[e][1] for e in members if e in latest_rating]
        raises = [latest_raise[e][1] for e in members if e in latest_raise]
        tenures = tenure[org] if org else [t for v in tenure.values() for t in v]
        return {
            "overtime": mean(overtime),
            "tenure": mean(tenures),
            "low_rating_pct": round(100 * sum(x in LOW_RATINGS for x in ratings) / len(ratings), 1) if ratings else None,
            "raise_pct": mean(raises),
        }

    members_by_org = defaultdict(set)
    for emp, org in org_of.items():
        members_by_org[org].add(emp)
    return {
        "as_of": source_date.isoformat(),
        "months": months,
        "trend": {org: {m: mean(v) for m, v in per.items()} for org, per in sorted(monthly.items())},
        "trend_company": {m: mean([h for per in monthly.values() for h in per.get(m, [])]) for m in months},
        "metrics": {org: org_metrics(members, org) for org, members in sorted(members_by_org.items())},
        "company": org_metrics(set(org_of), None),
    }


def embed(template: Path, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return template.read_text(encoding="utf-8").replace("__DATA__", payload)


def share_data(data: dict) -> dict:
    """Department-level view only: no per-employee rows, names, numbers or pseudonyms."""
    return {key: data[key] for key in ("ref_date", "total", "tier_counts", "orgs", "source", "notice")}


def build(result_path: Path, source_path: Path | None, out_dir: Path) -> tuple[Path, Path]:
    result = load_result(result_path)
    if result["ref_date"] is None:
        raise InputError("결과 엑셀에서 기준일을 찾을 수 없습니다")
    source = load_source(source_path, result["ref_date"]) if source_path else None
    data = {
        "ref_date": result["ref_date"].isoformat(),
        "total": len(result["employees"]),
        "tier_counts": {t: sum(e["tier"] == t for e in result["employees"]) for t in TIERS},
        "employees": result["employees"],
        "orgs": result["orgs"],
        "memo": result["memo"],
        "signals": list(SIGNALS),
        "source": source,
        "notice": SCORE_NOTICE,
    }
    share_html = embed(SHARE_TEMPLATE, share_data(data))
    if ANON_ID_RE.search(share_html):
        raise InputError("공유용 파일에 순번 ID가 들어가 생성을 중단합니다")
    out_dir.mkdir(parents=True, exist_ok=True)
    dashboard, share = out_dir / "dashboard.html", out_dir / "dashboard_share.html"
    dashboard.write_text(embed(TEMPLATE, data), encoding="utf-8")
    share.write_text(share_html, encoding="utf-8")
    return dashboard, share


def main() -> int:
    parser = argparse.ArgumentParser(description="hr-risk 결과로 퇴직 위험 대시보드를 만든다")
    parser.add_argument("--result", required=True, type=Path, help="퇴직위험_결과_YYYYMM.xlsx")
    parser.add_argument("--source", type=Path, help="같은 달 원본 인사데이터 엑셀 (선택)")
    parser.add_argument("--out", type=Path, help="출력 폴더 (기본: 결과 엑셀이 있는 폴더)")
    args = parser.parse_args()
    try:
        dashboard, share = build(args.result, args.source, (args.out or args.result.parent).resolve())
    except DateMismatchError as err:
        print(f"[중단] {err}. 같은 달의 결과 엑셀과 원본을 넣어 주세요.", file=sys.stderr)
        return EXIT_DATE_MISMATCH
    except (InputError, FileNotFoundError, KeyError, ValueError) as err:
        print(f"[중단] {err}", file=sys.stderr)
        return EXIT_BAD_INPUT
    print(f"dashboard: {dashboard}")
    print(f"share: {share}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
