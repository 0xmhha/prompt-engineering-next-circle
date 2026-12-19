"""Build dashboard.html and dashboard_share.html from an hr-risk result workbook.

Usage:
    python3 make_dashboard.py --result 퇴직위험_결과_YYYYMM.xlsx [--out DIR]

The dashboard only shows what the result workbook already holds. It never
re-scores anyone: filters narrow the rows on screen and nothing else. If a
sheet, column or value is missing, nothing is written and the script exits
with status 3.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import re
import sys
import zipfile
from pathlib import Path

from xlsx_read import read_workbook

TIERS = ("상", "중", "하")
UNJUDGED = "판단 불가"
AXES = ("평가 하락", "자기평가 괴리", "교육 부족", "승진 정체", "결근")
NOT_SMALL = "해당 없음"
SHARE_MIN_PEOPLE = 10  # same limit as 소규모 in hr-risk
SHARE_MIN_ORGS = 2  # one merged organization could be found by subtracting the rest from the total
SHEET_EMPLOYEES = "직원별_위험"
SHEET_RAW = "직원별_지표"
SHEET_ORGS = "조직별_위험"
SHEET_ORG_AXES = "조직별_지표"
SHEET_DEFINITIONS = "지표_정의"
SHEET_MEMO = "분석메모"
REQUIRED = {
    SHEET_EMPLOYEES: ("순번ID", "본부", "조직", "비교 집단", "종합 점수", "등급", *AXES, "성과 3구간", "근속 사분위", "판단 근거"),
    SHEET_RAW: ("순번ID", *AXES),
    SHEET_ORGS: ("조직", "인원", "판단 대상", "조직 점수", *TIERS, "상 비율", "소규모", "주요 축"),
    SHEET_ORG_AXES: ("조직", *AXES),
    SHEET_DEFINITIONS: ("축", "단위", "회사 평균 점수"),
    SHEET_MEMO: ("단계", "내용"),
}
REF_DATE_RE = re.compile(r"기준일 (\d{4})-(\d{2})-(\d{2})")
ANON_ID_RE = re.compile(r"\bE\d{3,}\b")
EXIT_BAD_INPUT = 3
SCORE_NOTICE = "종합 점수는 퇴사 확률(%)이 아니라 HR이 먼저 확인할 순서입니다."
FONTS = {400: "Regular", 600: "SemiBold", 700: "Bold"}
FONT_DIR = Path(__file__).with_name("fonts")
TEMPLATE = Path(__file__).with_name("template.html")
SHARE_TEMPLATE = Path(__file__).with_name("template_share.html")


class InputError(Exception):
    """The input workbook is missing a sheet or a value the dashboard needs."""


Row = dict[str, str | None]


def number(row: Row, column: str, sheet: str) -> float | str:
    """Return the cell as a number, or the 판단 불가 label as it is."""
    text = (row[column] or "").strip()
    if text == UNJUDGED:
        return UNJUDGED
    try:
        return float(text)
    except ValueError:
        raise InputError(f"`{sheet}` 시트의 `{column}` 열에 숫자도 `{UNJUDGED}`도 아닌 값이 있습니다") from None


def check_columns(book: dict[str, list[Row]]) -> None:
    """Stop with the names of every missing sheet, row and column, before anything is drawn."""
    problems = []
    for sheet, columns in REQUIRED.items():
        if sheet not in book:
            problems.append(f"시트 `{sheet}` 없음")
        elif not book[sheet]:
            problems.append(f"`{sheet}` 시트에 기록이 없음")
        elif missing := [c for c in columns if c not in book[sheet][0]]:
            problems.append(f"`{sheet}` 시트에 열 없음: {', '.join(missing)}")
    if problems:
        raise InputError("hr-risk 결과 엑셀의 형식이 다릅니다. " + " / ".join(problems))


def keyed(rows: list[Row], key: str, expected: list[str | None], sheet: str) -> dict[str | None, Row]:
    """Index rows by key and require exactly the expected keys, once each."""
    index = {r[key]: r for r in rows}
    if len(index) != len(rows) or set(index) != set(expected):
        raise InputError(f"`{sheet}` 시트의 `{key}` 목록이 다른 시트와 맞지 않습니다")
    return index


def survey(row: Row) -> dict | None:
    """Return the survey cells as written, or None when the workbook has no survey. Never part of a score."""
    prefix = "설문 "
    dims = {c.removeprefix(prefix): row[c] or UNJUDGED for c in row if c.startswith(prefix)}
    if not dims:
        return None
    numbers = {name: float(v) if re.fullmatch(r"\d+(\.\d+)?", v) else v for name, v in dims.items()}
    return {"n": row.get("응답자 수") or "0", "rate": row.get("응답률") or UNJUDGED, "dims": numbers}


def load_result(path: Path) -> dict:
    """Read the result workbook into the data the templates draw."""
    book = read_workbook(path)
    check_columns(book)
    match = REF_DATE_RE.match(book[SHEET_MEMO][0]["내용"] or "")
    if match is None:
        raise InputError(f"`{SHEET_MEMO}` 첫 행이 `기준일 YYYY-MM-DD`로 시작하지 않습니다")
    raw = keyed(book[SHEET_RAW], "순번ID", [r["순번ID"] for r in book[SHEET_EMPLOYEES]], SHEET_RAW)
    org_axes = keyed(book[SHEET_ORG_AXES], "조직", [r["조직"] for r in book[SHEET_ORGS]], SHEET_ORG_AXES)
    definitions = keyed(book[SHEET_DEFINITIONS], "축", list(AXES), SHEET_DEFINITIONS)
    employees = [
        {
            "id": r["순번ID"],
            "division": r["본부"],
            "org": r["조직"],
            "grade": r["비교 집단"],
            "score": number(r, "종합 점수", SHEET_EMPLOYEES),
            "tier": r["등급"],
            "axes": {a: number(r, a, SHEET_EMPLOYEES) for a in AXES},
            "raw": {a: number(raw[r["순번ID"]], a, SHEET_RAW) for a in AXES},
            "performance": r["성과 3구간"],
            "tenure": r["근속 사분위"],
            "reason": r["판단 근거"],
        }
        for r in book[SHEET_EMPLOYEES]
    ]
    if unknown := {e["tier"] for e in employees} - {*TIERS, UNJUDGED}:
        raise InputError(f"`{SHEET_EMPLOYEES}` 시트의 `등급`에 모르는 값이 {len(unknown)}종 있습니다")
    orgs = [
        {
            "org": r["조직"],
            "n": number(r, "인원", SHEET_ORGS),
            "judged": number(r, "판단 대상", SHEET_ORGS),
            "score": number(r, "조직 점수", SHEET_ORGS),
            "counts": {t: number(r, t, SHEET_ORGS) for t in TIERS},
            "high_ratio": number(r, "상 비율", SHEET_ORGS),
            "small": r["소규모"] != NOT_SMALL,
            "main_axes": r["주요 축"],
            "axes": {a: number(org_axes[r["조직"]], a, SHEET_ORG_AXES) for a in AXES},
            "survey": survey(org_axes[r["조직"]]),
        }
        for r in book[SHEET_ORGS]
    ]
    return {
        "ref_date": dt.date(*map(int, match.groups())).isoformat(),
        "total": len(employees),
        "tier_counts": {t: sum(e["tier"] == t for e in employees) for t in (*TIERS, UNJUDGED)},
        "employees": employees,
        "orgs": orgs,
        "memo": [{"step": r["단계"] or "", "text": r["내용"] or ""} for r in book[SHEET_MEMO]],
        "axes": list(AXES),
        "units": {a: (definitions[a]["단위"] or "").split(" (")[0] for a in AXES},
        "company": {a: number(definitions[a], "회사 평균 점수", SHEET_DEFINITIONS) for a in AXES},
        "notice": SCORE_NOTICE,
    }


def embed(template: Path, data: dict) -> str:
    """Fill the template. Fonts go inside the page because it must open without a network."""
    html = template.read_text(encoding="utf-8")
    for weight, name in FONTS.items():
        if (mark := f"__FONT_{weight}__") in html:
            font = (FONT_DIR / f"Pretendard-{name}.subset.woff2").read_bytes()
            html = html.replace(mark, base64.b64encode(font).decode("ascii"))
    return html.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))


def merge_small(orgs: list[dict]) -> tuple[list[dict], dict | None]:
    """Split organizations into those shown alone and one merged row.

    Every small organization is merged. The next smallest ones join until the
    row holds at least two organizations and ten people, so that nobody can
    subtract the shown rows from the total and read one small team.
    """
    merged = [o for o in orgs if o["small"]]
    if not merged:
        return orgs, None
    rest = sorted((o for o in orgs if not o["small"]), key=lambda o: -o["n"])
    while rest and (len(merged) < SHARE_MIN_ORGS or sum(o["n"] for o in merged) < SHARE_MIN_PEOPLE):
        merged.append(rest.pop())
    names = [o["org"] for o in merged]
    return [o for o in orgs if o["org"] not in names], {
        "names": names,
        "n": sum(o["n"] for o in merged),
        "counts": {t: sum(o["counts"][t] for o in merged) for t in TIERS},
    }


def share_data(data: dict) -> dict:
    """Department-level view only: no per-employee rows, pseudonyms, memo, survey, or numbers of a small team."""
    shown, merged = merge_small(data["orgs"])
    shown = [{key: value for key, value in o.items() if key != "survey"} for o in shown]
    return {**{key: data[key] for key in ("ref_date", "total", "tier_counts", "axes", "company", "notice")}, "orgs": shown, "merged": merged}


def build(result_path: Path, out_dir: Path) -> tuple[Path, Path]:
    """Write both pages and return their paths."""
    data = load_result(result_path)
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
    parser.add_argument("--out", type=Path, help="출력 폴더 (기본: 결과 엑셀이 있는 폴더)")
    args = parser.parse_args()
    try:
        dashboard, share = build(args.result, (args.out or args.result.parent).resolve())
    except FileNotFoundError:
        print(f"[중단] 결과 엑셀을 찾을 수 없습니다: {args.result}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except zipfile.BadZipFile:
        print(f"[중단] 엑셀(.xlsx) 파일이 아닙니다: {args.result}", file=sys.stderr)
        return EXIT_BAD_INPUT
    except (InputError, KeyError, ValueError) as err:
        print(f"[중단] {err}", file=sys.stderr)
        return EXIT_BAD_INPUT
    print(f"dashboard: {dashboard}")
    print(f"share: {share}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
