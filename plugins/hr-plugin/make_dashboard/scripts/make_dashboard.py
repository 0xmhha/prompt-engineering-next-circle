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
import hashlib
import json
import math
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True  # leave no __pycache__ in the installed plugin folder
from xlsx_read import read_workbook  # noqa: E402 - the line above must run first

TIERS = ("상", "중", "하")
UNJUDGED = "판단 불가"
AXES = ("평가 하락", "자기평가 괴리", "교육 부족", "승진 정체", "결근")
NOT_APPLICABLE = "해당 없음"
NO_SIGNAL = "해당 신호 없음"
PERFORMANCE = ("고", "중", "저", "없음")
TENURE = ("Q1", "Q2", "Q3", "Q4", UNJUDGED)
MAX_SCORE = 100
TIER_ENDS = (10, 40)  # hr-risk: the first 10% are 상, everyone up to 40% is at least 중
ON_LEAVE = {"예": True, "아니오": False}
ABSENCE = "결근"
ABSENCE_MONTHS = 12  # pay months the 결근 axis looks at
ROUNDING = 0.11  # averages of values already rounded to one decimal may differ this much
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
    SHEET_RAW: ("순번ID", *AXES, "휴직 여부", "근태 개월 수"),
    SHEET_ORGS: ("조직", "인원", "판단 대상", "조직 점수", *TIERS, "상 비율", "소규모", "주요 축"),
    SHEET_ORG_AXES: ("조직", *AXES),
    SHEET_DEFINITIONS: ("축", "단위", "상한", "회사 기준값", "회사 평균 점수", "0점 인원", "100점 인원", "판단 불가 인원"),
    SHEET_MEMO: ("단계", "내용"),
}
REF_DATE_RE = re.compile(r"기준일 (\d{4})-(\d{2})-(\d{2})")
ANON_ID_RE = re.compile(r"\bE\d{3,}\b")
EXIT_BAD_INPUT = 3
SCORE_NOTICE = "종합 점수는 퇴사 확률(%)이 아니라 위험 신호가 겹친 정도입니다. 만날 순서는 등급과 성과로 정합니다."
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
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise InputError(f"`{sheet}` 시트의 `{column}` 열에 숫자도 `{UNJUDGED}`도 아닌 값이 있습니다")
    return value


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


def main_axes(text: str | None, nothing: str, sheet: str, column: str) -> list[str]:
    """Return the axis names in the order hr-risk wrote them.

    The dashboard must not pick them again: hr-risk ranks unrounded scores, so
    ranking the rounded ones in the workbook can give a different answer.
    """
    if text == nothing:
        return []
    names = [next((a for a in AXES if part == a or part.startswith(a + " ")), None) for part in (text or "").split(", ")]
    if None in names:
        raise InputError(f"`{sheet}` 시트의 `{column}` 열을 읽을 수 없습니다")
    return [n for n in names if n]


def expected_tiers(judged: int) -> tuple[int, int, int]:
    """Return how many people hr-risk's rule puts in 상, 중 and 하. Halves round up."""
    high, high_or_mid = ((judged * share + 50) // 100 for share in TIER_ENDS)
    return high, high_or_mid - high, judged - high_or_mid


def check_values(data: dict) -> None:
    """Stop when the sheets contradict each other, because one of two numbers on screen would be wrong."""
    people, problems = data["employees"], []

    def known(values: list[float | str]) -> list[float]:
        return [v for v in values if isinstance(v, float)]

    def differs(shown: float | str, values: list[float | str]) -> bool:
        numbers = known(values)
        if not numbers or not isinstance(shown, float):
            return bool(numbers) or isinstance(shown, float)
        return abs(sum(numbers) / len(numbers) - shown) > ROUNDING

    def count(label: str, wrong: int) -> None:
        if wrong:
            problems.append(f"{label} {wrong}건")

    count("빈칸인 순번ID·본부·조직·비교 집단", sum(not e[k] for e in people for k in ("id", "division", "org", "grade")))
    count("정해진 값이 아닌 성과 3구간", sum(e["performance"] not in PERFORMANCE for e in people))
    count("정해진 값이 아닌 근속 사분위", sum(e["tenure"] not in TENURE for e in people))
    count("예나 아니오가 아닌 휴직 여부", sum(e["on_leave"] is None for e in people))
    count("0~12의 정수가 아닌 근태 개월 수", sum(e["months"] not in range(ABSENCE_MONTHS + 1) for e in people))
    count("근태 기록이 없는데 결근 점수가 있는 직원", sum(e["months"] == 0 and e["axes"][ABSENCE] != UNJUDGED for e in people))
    count("0~100을 벗어난 점수", sum(not 0 <= v <= MAX_SCORE for e in people for v in known([e["score"], *e["axes"].values()])))
    count("등급과 종합 점수의 판단 불가가 어긋난 직원", sum((e["tier"] == UNJUDGED) != (e["score"] == UNJUDGED) for e in people))
    count("축 점수와 원값의 판단 불가가 어긋난 값", sum((e["axes"][a] == UNJUDGED) != (e["raw"][a] == UNJUDGED) for e in people for a in AXES))
    count("0점이거나 판단 불가인 축이 판단 근거에 있는 직원", sum(any(e["axes"][a] in (0.0, UNJUDGED) for a in e["main"]) for e in people))
    ranges = [known([e["score"] for e in people if e["tier"] == t]) for t in TIERS]
    ranges = [r for r in ranges if r]
    count("등급 순서와 어긋난 종합 점수", sum(min(upper) < max(lower) for upper, lower in zip(ranges, ranges[1:])))
    found = tuple(data["tier_counts"][t] for t in TIERS)
    if found != (expected := expected_tiers(sum(found))):
        problems.append("상/중/하 인원이 hr-risk 기준(앞 10%, 40%까지, 나머지)과 다름: {}/{}/{}명, 기준은 {}/{}/{}명".format(*found, *expected))
    members: dict[str, list[dict]] = {}
    for e in people:
        members.setdefault(e["org"], []).append(e)
    count("두 시트 중 한쪽에만 있는 조직", len(set(members) ^ {o["org"] for o in data["orgs"]}))
    for o in data["orgs"]:
        own = members.get(o["org"], [])
        tiers = Counter(e["tier"] for e in own)
        if o["n"] != len(own) or o["judged"] != len(own) - tiers[UNJUDGED] or any(o["counts"][t] != tiers[t] for t in TIERS):
            problems.append(f"직원 시트와 인원이 다른 조직 `{o['org']}`")
        if differs(o["score"], [e["score"] for e in own]) or any(differs(o["axes"][a], [e["axes"][a] for e in own]) for a in AXES):
            problems.append(f"직원 시트와 평균 점수가 다른 조직 `{o['org']}`")
    for a in AXES:
        values = [e["axes"][a] for e in people]
        if differs(data["company"][a], values) or data["rules"][a]["unknown"] != values.count(UNJUDGED):
            problems.append(f"직원 시트와 회사 평균 또는 판단 불가 인원이 다른 축 `{a}`")
    if problems:
        raise InputError("결과 엑셀의 값이 서로 맞지 않습니다. " + " / ".join(problems))


def roster_key(employees: list[dict]) -> str:
    """Identify who each 순번ID stands for. When people join or leave, the IDs shift and this changes."""
    rows = sorted((e["id"], e["division"], e["org"], e["grade"]) for e in employees)
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()[:12]


def survey(row: Row) -> dict | None:
    """Return the survey cells as written, or None when the workbook has no survey. Never part of a score."""
    prefix = "설문 "
    dims = {c.removeprefix(prefix): row[c] or UNJUDGED for c in row if c.startswith(prefix)}
    if not dims:
        return None
    numbers = {name: float(v) if re.fullmatch(r"\d+(\.\d+)?", v) else v for name, v in dims.items()}
    return {"id": row.get("설문") or "", "n": row.get("응답자 수") or "0", "rate": row.get("응답률") or UNJUDGED, "dims": numbers}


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
            "on_leave": ON_LEAVE.get((raw[r["순번ID"]]["휴직 여부"] or "").strip()),
            "months": number(raw[r["순번ID"]], "근태 개월 수", SHEET_RAW),
            "performance": r["성과 3구간"],
            "tenure": r["근속 사분위"],
            "main": main_axes(r["판단 근거"], NO_SIGNAL, SHEET_EMPLOYEES, "판단 근거"),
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
            "small": r["소규모"] != NOT_APPLICABLE,
            "main": main_axes(r["주요 축"], NOT_APPLICABLE, SHEET_ORGS, "주요 축"),
            "axes": {a: number(org_axes[r["조직"]], a, SHEET_ORG_AXES) for a in AXES},
            "survey": survey(org_axes[r["조직"]]),
        }
        for r in book[SHEET_ORGS]
    ]
    data = {
        "ref_date": dt.date(*map(int, match.groups())).isoformat(),
        "total": len(employees),
        "tier_counts": {t: sum(e["tier"] == t for e in employees) for t in (*TIERS, UNJUDGED)},
        "employees": employees,
        "orgs": orgs,
        "memo": [{"step": r["단계"] or "", "text": r["내용"] or ""} for r in book[SHEET_MEMO]],
        "axes": list(AXES),
        "units": {a: (definitions[a]["단위"] or "").split(" (")[0] for a in AXES},
        "company": {a: number(definitions[a], "회사 평균 점수", SHEET_DEFINITIONS) for a in AXES},
        "rules": {
            a: {
                "cap": number(definitions[a], "상한", SHEET_DEFINITIONS),
                "base": None if definitions[a]["회사 기준값"] == NOT_APPLICABLE else number(definitions[a], "회사 기준값", SHEET_DEFINITIONS),
                "zero": number(definitions[a], "0점 인원", SHEET_DEFINITIONS),
                "full": number(definitions[a], "100점 인원", SHEET_DEFINITIONS),
                "unknown": number(definitions[a], "판단 불가 인원", SHEET_DEFINITIONS),
            }
            for a in AXES
        },
        "roster": roster_key(employees),
        "notice": SCORE_NOTICE,
    }
    check_values(data)
    return data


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
    shown = [{key: value for key, value in o.items() if key not in ("survey", "main")} for o in shown]
    return {**{key: data[key] for key in ("ref_date", "total", "tier_counts", "axes", "company")}, "orgs": shown, "merged": merged}


def build(result_path: Path, out_dir: Path) -> tuple[Path, Path, dict]:
    """Write both pages and return their paths and the data shown."""
    data = load_result(result_path)
    shared = share_data(data)
    if ANON_ID_RE.search(json.dumps(shared, ensure_ascii=False)):  # the data only: font bytes can look like an ID
        raise InputError("공유용 파일에 순번 ID가 들어가 생성을 중단합니다")
    out_dir.mkdir(parents=True, exist_ok=True)
    dashboard, share = out_dir / "dashboard.html", out_dir / "dashboard_share.html"
    dashboard.write_text(embed(TEMPLATE, data), encoding="utf-8")
    share.write_text(embed(SHARE_TEMPLATE, shared), encoding="utf-8")
    return dashboard, share, data


def main() -> int:
    parser = argparse.ArgumentParser(description="hr-risk 결과로 퇴직 위험 대시보드를 만든다")
    parser.add_argument("--result", required=True, type=Path, help="퇴직위험_결과_YYYYMM.xlsx")
    parser.add_argument("--out", type=Path, help="출력 폴더 (기본: 결과 엑셀이 있는 폴더)")
    args = parser.parse_args()
    try:
        dashboard, share, data = build(args.result, (args.out or args.result.parent).resolve())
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
    print(f"기준일: {data['ref_date']}")
    print(f"대상: {data['total']}명 ({', '.join(f'{tier} {count}명' for tier, count in data['tier_counts'].items())})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
