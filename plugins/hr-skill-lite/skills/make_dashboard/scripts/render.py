"""Build the data of each version and fill the HTML template.

Three versions share one template (assets/template.html):
  named         HR version with names, employee numbers and notes (HR workbook given)
  pseudonymous  HR version with pseudonyms only (result workbook alone)
  share         team-level panels only: no row per person, no pseudonym (D-14)

Team values are computed here, once, for every version. A team-month with fewer
than 3 people is left out (D-16); on the share version a team with fewer than 3
scored people also has its grades and team metrics left out (D-18, O-2).
"""

import html
import json
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import mean
from typing import Any, Final

from indicators import (
    HIGH_FROM,
    INDICATORS,
    LOW_PAY,
    LOW_PAY_RATIO,
    LOW_RAISE,
    LOW_RAISE_PCT,
    MID_FROM,
    NO_TRAINING,
    OVERTIME_UP,
    OVERTIME_UP_HOURS,
    POINTS,
    RATING_DOWN,
    TALENT_UNDERPAID,
    Computation,
)
from inputs import GRADES, UNCLASSIFIED, Result

__all__ = ["MIN_GROUP", "Version", "build_payload", "fill_template", "ratio_text"]

MIN_GROUP: Final = 3
Version = str  # "named" | "pseudonymous" | "share"
_TEMPLATE: Final = Path(__file__).resolve().parent.parent / "assets" / "template.html"
_VALIDATION_LABELS: Final = (
    "검증 인원", "퇴사자", "전체 퇴사율", "상·중 포착", "상 등급 퇴사자", "하 등급 퇴사자", "상 등급 잔류자",
)
_QUALITY_LABELS: Final = ("제외한 근태 행", "제외한 평가 행")
_ALL_GRADES: Final = (*GRADES, UNCLASSIFIED)

NO_ORIGINAL: Final = "원본 인사 엑셀이 없어 표시하지 않습니다"
NO_SUMMARY: Final = "요약 시트가 없어 표시하지 않습니다"


def _round(value: float | None, places: int = 1) -> float | None:
    if value is None:
        return None
    quantum = Decimal(1).scaleb(-places)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def ratio_text(high: int, total: int) -> str:
    """상 ÷ 전체 인원 × 100, one decimal, half up. '계산 불가' when nobody is counted."""
    if total == 0:
        return "계산 불가"
    return str((Decimal(high * 100) / Decimal(total)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _share(part: int, whole: int) -> float | None:
    return _round(part * 100 / whole) if whole else None


def _mean(values: list[float]) -> float | None:
    return _round(mean(values)) if values else None


def _metrics(people: list) -> dict[str, float | None]:
    """Team-level heatmap values for a group of scored people."""
    n = len(people)
    return {
        "ot_recent": _mean([p.ot_recent for p in people if p.ot_recent is not None]),
        "ot_diff": _mean([p.ot_diff for p in people if p.ot_diff is not None]),
        "rating_down": _share(sum(RATING_DOWN in p.hits for p in people), n),
        "low_raise": _share(sum(LOW_RAISE in p.hits for p in people), n),
        "low_pay": _share(sum(LOW_PAY in p.hits for p in people), n),
        "no_training": _share(sum(NO_TRAINING in p.hits for p in people), n),
        "talent": _share(sum(TALENT_UNDERPAID in p.hits for p in people), n),
    }


def _monthly(people: list, months: list[str]) -> tuple[list[float | None], list[int]]:
    values, counts = [], []
    for month in months:
        hours = [p.monthly[month] for p in people if month in p.monthly]
        counts.append(len(hours))
        values.append(_round(mean(hours)) if len(hours) >= MIN_GROUP else None)
    return values, counts


def _person_values(person) -> dict[str, Any]:
    return {
        "ot_recent": _round(person.ot_recent),
        "ot_prior": _round(person.ot_prior),
        "ot_diff": _round(person.ot_diff),
        "rating_latest": person.rating_latest,
        "rating_prev": person.rating_prev,
        "raise": _round(person.raise_latest),
        "pay_ratio": _round(person.pay_ratio, 2),
        "trainings": person.trainings,
        "hits": list(person.hits),
        "missing": person.missing,
    }


def build_payload(
    version: Version, result: Result, comp: Computation | None, id_map: dict[str, str] | None, checked: int | None
) -> dict[str, Any]:
    """Return the JSON data one page is drawn from. The share payload holds no per-person value."""
    rows = result.rows
    counts = Counter(r.grade for r in rows)
    totals = {g: counts.get(g, 0) for g in _ALL_GRADES}
    totals["전체"] = len(rows)
    totals["ratio"] = ratio_text(totals["상"], len(rows))

    summary = result.summary
    payload: dict[str, Any] = {
        "version": version,
        "referenceDate": (summary.get("기준일") or None) if summary is not None else None,
        "notScored": result.summary_int("대상 아님"),
        "summaryMissing": summary is None,
        "hasOriginal": comp is not None,
        "checked": checked,
        "totals": totals,
        "validation": {k: summary[k] for k in _VALIDATION_LABELS if summary and summary.get(k)},
        "dataQuality": {k: summary[k] for k in _QUALITY_LABELS if summary and summary.get(k)},
        "hypotheses": [
            [f"{RATING_DOWN} ({POINTS[RATING_DOWN]}점)", "최근 평가등급이 직전 주기보다 낮음 (S>A>B>C>D)"],
            [f"{LOW_RAISE} ({POINTS[LOW_RAISE]}점)", f"값이 있는 가장 최근 인상률 ≤ {LOW_RAISE_PCT:g}%"],
            [f"{LOW_PAY} ({POINTS[LOW_PAY]}점)", f"최근 기본급 ÷ 급여 밴드 중간값 < {LOW_PAY_RATIO:g}"],
            [f"{OVERTIME_UP} ({POINTS[OVERTIME_UP]}점)", f"최근 3개월(기준월 포함) 평균 초과근무 − 직전 6개월 평균 ≥ {OVERTIME_UP_HOURS:g}시간"],
            [f"{NO_TRAINING} ({POINTS[NO_TRAINING]}점)", "기준일 전 1년 동안 수료한 교육 없음"],
            [f"{TALENT_UNDERPAID} ({POINTS[TALENT_UNDERPAID]}점)", "최근 평가 S·A이면서 낮은 인상률 또는 밴드 하단 급여"],
            ["등급", f"{HIGH_FROM}점 이상 상, {MID_FROM}~{HIGH_FROM - 1}점 중, {MID_FROM - 1}점 이하 하"],
        ],
        "points": dict(POINTS),
        "minGroup": MIN_GROUP,
    }

    # Teams in the result's order of first appearance, sorted by division then team.
    by_team: dict[tuple[str, str], list] = defaultdict(list)
    for row in rows:
        by_team[(row.division, row.team)].append(row)
    people_by_team: dict[tuple[str, str], list] = defaultdict(list)
    if comp is not None and id_map is not None:
        for row in rows:
            people_by_team[(row.division, row.team)].append(comp.people[id_map[row.pid]])

    teams = []
    for (division, team), members in sorted(by_team.items()):
        n = len(members)
        hidden = version == "share" and n < MIN_GROUP
        entry: dict[str, Any] = {
            "division": division,
            "team": team,
            "n": n,
            "hidden": hidden,
            "grades": None if hidden else {g: sum(m.grade == g for m in members) for g in _ALL_GRADES},
            "metrics": None,
            "monthly": None,
        }
        if comp is not None:
            group = people_by_team[(division, team)]
            entry["metrics"] = None if hidden else _metrics(group)
            entry["monthly"], counts_by_month = _monthly(group, comp.months)
            if version != "share":
                entry["monthlyN"] = counts_by_month
        teams.append(entry)
    payload["teams"] = teams

    if comp is not None:
        everyone = list(comp.people.values())
        payload["months"] = comp.months
        payload["recentFrom"] = len(comp.months) - 3
        payload["company"] = {
            "metrics": _metrics(everyone),
            "monthly": _monthly(everyone, comp.months)[0],
            "person": {
                "ot_recent": _mean([p.ot_recent for p in everyone if p.ot_recent is not None]),
                "ot_prior": _mean([p.ot_prior for p in everyone if p.ot_prior is not None]),
                "ot_diff": _mean([p.ot_diff for p in everyone if p.ot_diff is not None]),
                "rating_down": _share(sum(RATING_DOWN in p.hits for p in everyone), len(everyone)),
                "raise": _mean([p.raise_latest for p in everyone if p.raise_latest is not None]),
                "pay_ratio": _round(mean([p.pay_ratio for p in everyone if p.pay_ratio is not None]), 2)
                if any(p.pay_ratio is not None for p in everyone) else None,
                "trainings": _mean([float(p.trainings) for p in everyone]),
            },
        }

    if version != "share":
        people = []
        for row in rows:
            item: dict[str, Any] = {
                "pid": row.pid,
                "division": row.division,
                "team": row.team,
                "score": row.score,
                "grade": row.grade,
                "reasons": list(row.reasons),
                "values": None,
            }
            if version == "named" and comp is not None and id_map is not None:
                person = comp.people[id_map[row.pid]]
                item.update(eid=person.employee_id, name=person.name, values=_person_values(person))
            people.append(item)
        people.sort(key=lambda p: (-(p["score"] if p["score"] is not None else -1), p["pid"]))
        payload["people"] = people
        payload["indicators"] = list(INDICATORS)

    payload["notShown"] = _not_shown(version, payload)
    return payload


def _not_shown(version: Version, payload: dict[str, Any]) -> list[str]:
    """One line per panel that cannot be drawn, with its reason; the CLI prints these too."""
    lines = []
    if payload["summaryMissing"]:
        lines.append(f"핵심 요약의 기준일과 대상 아님, 상세의 검증 결과: {NO_SUMMARY}")
    elif not payload["validation"]:
        lines.append("상세의 검증 결과: 검증 결과가 결과 엑셀에 없습니다")
    if not payload["hasOriginal"]:
        panels = "조직 히트맵, 월간 추이" if version == "share" else "직원별 지표, 조직 히트맵, 월간 추이, 메모"
        lines.append(f"{panels}: {NO_ORIGINAL}")
    hidden = [t for t in payload["teams"] if t["hidden"]]
    if hidden:
        lines.append(f"팀 {len(hidden)}개의 등급 분포와 팀 지표: 채점 인원 {MIN_GROUP}명 미만이라 표시하지 않습니다")
    return lines


def _summary_lines(payload: dict[str, Any]) -> tuple[str, str]:
    t = payload["totals"]
    ratio = t["ratio"] + ("%" if t["ratio"] != "계산 불가" else "")
    first = (
        f"전체 인원 {t['전체']}명 · 상 {t['상']}명 · 중 {t['중']}명 · 하 {t['하']}명 · "
        f"미분류 {t[UNCLASSIFIED]}명 · 고위험 비율 {ratio}"
    )
    if payload["summaryMissing"]:
        second = "요약 시트가 없어 기준일과 대상 아님을 표시하지 않습니다"
    else:
        date = payload["referenceDate"] or "요약에 없음"
        not_scored = f"{payload['notScored']}명" if payload["notScored"] is not None else "요약에 없음"
        second = f"기준일 {date} · 대상 아님 {not_scored}"
    return first, second


def _static_team_table(payload: dict[str, Any]) -> str:
    """Team grade counts as plain HTML, so the page shows them where scripts do not run.

    The script replaces this table with the bar chart; the numbers are the same payload values.
    """
    head = "".join(f"<th>{h}</th>" for h in ("본부 · 팀", "인원", *_ALL_GRADES))
    rows = []
    for t in payload["teams"]:
        name = html.escape(f"{t['division']} · {t['team']}")
        if t["hidden"]:
            cells = f'<td colspan="{len(_ALL_GRADES)}">채점 인원 {MIN_GROUP}명 미만이라 표시하지 않음</td>'
        else:
            cells = "".join(f'<td class="num">{t["grades"][g]}</td>' for g in _ALL_GRADES)
        rows.append(f'<tr><td>{name}</td><td class="num">{t["n"]}</td>{cells}</tr>')
    totals = payload["totals"]
    rows.append(
        '<tr class="avg"><td>전체</td>'
        f'<td class="num">{totals["전체"]}</td>'
        + "".join(f'<td class="num">{totals[g]}</td>' for g in _ALL_GRADES)
        + "</tr>"
    )
    return f'<table class="static-teams"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


_TITLES: Final = {
    "named": "HR용 · 실명",
    "pseudonymous": "HR용 · 가명",
    "share": "공유용 · 조직 단위",
}


def fill_template(version: Version, month: str, payload: dict[str, Any]) -> str:
    """Return the finished single-file HTML page."""
    first, second = _summary_lines(payload)
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = _TEMPLATE.read_text(encoding="utf-8")
    values = {
        "{{TITLE}}": html.escape(f"퇴직 위험 대시보드 {month[:4]}-{month[4:]} ({_TITLES[version]})"),
        "{{VERSION_LABEL}}": html.escape(_TITLES[version]),
        "{{SUMMARY_LINE}}": html.escape(first),
        "{{SUMMARY_DATE_LINE}}": html.escape(second),
        "{{STATIC_TEAM_TABLE}}": _static_team_table(payload),
        "{{DATA_JSON}}": data,
    }
    for key, value in values.items():
        if key not in page:
            raise RuntimeError(f"template.html has no {key}")
        page = page.replace(key, value)
    return page
