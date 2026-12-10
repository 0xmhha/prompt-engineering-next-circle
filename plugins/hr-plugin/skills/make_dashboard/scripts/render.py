"""Build the data of each dashboard version and write it into the HTML template.

Three versions share one template:

- named: names and employee numbers, notes keyed by employee number. Written to private/.
- pseudonymous: pseudonyms only, notes keyed by this run's pseudonyms. Used when no
  HR workbook or pseudonym map was given.
- share: team-level panels only, no per-person rows, no notes.
"""

import json
import os
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from typing import Final

from sources import GRADES, UNCLASSIFIED, Identity, ResultData

__all__ = ["Variant", "build_payload", "render_html", "write_html"]

TEMPLATE: Final = Path(__file__).resolve().parent.parent / "assets" / "template.html"
_DATA_MARK: Final = "__DATA__"
_TITLE_MARK: Final = "__TITLE__"
NOTES_STORAGE_KEY: Final = "hr-risk-notes:v1"
_PRIVATE_FILE_MODE: Final = 0o600
_PUBLIC_FILE_MODE: Final = 0o644
# Characters that could end the JSON <script> block or start markup inside it.
_JSON_ESCAPES: Final = {ord("<"): "\\u003c", ord(">"): "\\u003e", ord("&"): "\\u0026"}


class Variant(Enum):
    """Which dashboard version is being built."""

    NAMED = "named"
    PSEUDONYMOUS = "pseudonymous"
    SHARE = "share"


_TITLES: Final = {
    Variant.NAMED: "퇴직 위험 대시보드 (HR 전용)",
    Variant.PSEUDONYMOUS: "퇴직 위험 대시보드 (HR 전용, 가명)",
    Variant.SHARE: "퇴직 위험 대시보드 (공유용, 조직 단위)",
}
_LABELS: Final = {
    Variant.NAMED: "HR 전용: 이름과 사번 포함",
    Variant.PSEUDONYMOUS: "HR 전용: 가명ID만 표시",
    Variant.SHARE: "공유용: 조직 단위 집계만 포함, 개인 목록 없음",
}
_BANNERS: Final = {
    Variant.NAMED: [
        "이 파일에는 이름과 사번이 들어 있습니다. HR 담당자 밖으로 보내지 말고 private 폴더에만 두세요.",
    ],
    Variant.PSEUDONYMOUS: [],
    Variant.SHARE: [
        "공유용 파일입니다. 조직 단위 집계만 담았고 개인 목록, 검색, 확인 메모는 넣지 않았습니다.",
    ],
}
_SEARCH_PLACEHOLDER: Final = {
    Variant.NAMED: "이름, 사번, 가명ID",
    Variant.PSEUDONYMOUS: "가명ID",
    Variant.SHARE: "",
}
NOTE_EMPLOYEE_NUMBER: Final = "메모는 이 브라우저에 사번 기준으로 저장되어 다음 달에도 이어집니다. 내보낸 파일에는 사번이 들어 있으니 private 폴더처럼 보관하세요."
NOTE_PSEUDONYM: Final = "원본 인사데이터가 없어 메모가 이번 실행의 가명ID에 묶입니다. 다음 달 결과에서는 이어지지 않습니다."
NOTE_SHARE: Final = "공유 버전에는 확인 메모가 없습니다"


def _metric_off(data: ResultData) -> list[str | None]:
    """Say why a heatmap column is empty for everyone: its factor is off."""
    reasons: list[str | None] = []
    for index, name in enumerate(data.metric_names):
        company = data.company_metrics[index] if index < len(data.company_metrics) else None
        off = next((f for f in data.factors_off if f["name"] and name.startswith(f["name"])), None)
        reasons.append(f"꺼진 요인: {off['reason']}" if company is None and off else None)
    return reasons


def _backtest(data: ResultData, variant: Variant) -> dict[str, object] | None:
    if data.backtest is None:
        return None
    payload: dict[str, object] = {
        **data.backtest,
        "low_count": len(data.leavers_graded_low),
        "stayed_count": len(data.high_who_stayed),
    }
    if variant is not Variant.SHARE:
        payload["low_ids"] = data.leavers_graded_low
        payload["stayed_ids"] = data.high_who_stayed
    return payload


def _employees(data: ResultData, variant: Variant, identities: Mapping[str, Identity]) -> list[dict[str, object]]:
    if variant is Variant.SHARE:
        return []
    rows = []
    for employee in data.employees:
        row = dict(employee)
        identity = identities.get(str(employee["pid"]))
        row["name"] = identity.name if identity and identity.name else ("" if variant is Variant.NAMED else None)
        row["emp"] = identity.employee_number if identity else None
        rows.append(row)
    return rows


def _count(value: object, fallback: int) -> int:
    text = str(value) if value is not None else ""
    return int(text) if text.isdigit() else fallback


def _population(data: ResultData) -> dict[str, int]:
    return {
        "employees": _count(data.info.get("재직자"), len(data.employees)),
        "teams": _count(data.info.get("조직"), len(data.teams)),
        "divisions": _count(data.info.get("본부"), len({t["division"] for t in data.teams})),
    }


_PERCENT_DIGITS: Final = 1


def _totals(data: ResultData) -> dict[str, object]:
    """Count the whole company by grade from the employee sheet.

    These are the tiles that do not follow the filter: the total, the
    unclassified count, and the share of 상 among everyone.
    """
    counts = {g: 0 for g in (*GRADES, UNCLASSIFIED)}
    for employee in data.employees:
        counts[str(employee["grade"])] += 1
    people = len(data.employees)
    ratio = round(100 * counts[GRADES[0]] / people, _PERCENT_DIGITS) if people else None
    return {"people": people, "counts": counts, "high_ratio": ratio}


def _teams(data: ResultData) -> list[dict[str, object]]:
    """Attach each team's unclassified count, taken from the employee sheet."""
    unclassified: dict[tuple[str, str], int] = {}
    for employee in data.employees:
        if employee["grade"] == UNCLASSIFIED:
            key = (str(employee["team"]), str(employee["division"]))
            unclassified[key] = unclassified.get(key, 0) + 1
    return [{**team, "unclassified": unclassified.get((str(team["name"]), str(team["division"])), 0)} for team in data.teams]


def build_payload(
    data: ResultData, variant: Variant, identities: Mapping[str, Identity], identity_note: str | None
) -> dict[str, object]:
    """Return the JSON the template renders for one version.

    The share version gets no per-person data at all: no employee rows and no
    counterexample pseudonyms.
    """
    notes_mode = {Variant.NAMED: "employee_number", Variant.PSEUDONYMOUS: "pseudonym", Variant.SHARE: None}[variant]
    storage_key = NOTES_STORAGE_KEY if variant is Variant.NAMED else f"{NOTES_STORAGE_KEY}:pseudo:{data.reference_date}"
    note_text = {Variant.NAMED: NOTE_EMPLOYEE_NUMBER, Variant.PSEUDONYMOUS: NOTE_PSEUDONYM, Variant.SHARE: NOTE_SHARE}
    return {
        "variant": variant.value,
        "title": _TITLES[variant],
        "version_label": _LABELS[variant],
        "banners": _BANNERS[variant],
        "search_placeholder": _SEARCH_PLACEHOLDER[variant],
        "source_name": data.source_name,
        "reference_date": data.reference_date,
        "reference_source": data.reference_source,
        "event": data.info.get("예측 대상"),
        "rules_version": data.info.get("규칙 버전"),
        "population": _population(data),
        "has_people": variant is Variant.NAMED,
        "identity_note": identity_note if variant is not Variant.SHARE else None,
        "notes": {
            "enabled": variant is not Variant.SHARE,
            "mode": notes_mode,
            "storage_key": storage_key,
            "note": note_text[variant],
        },
        "indicators": data.indicators,
        "employees": _employees(data, variant, identities),
        "teams": _teams(data),
        "totals": _totals(data),
        "metric_names": data.metric_names,
        "company_metrics": data.company_metrics,
        "metric_off": _metric_off(data),
        "trend": data.trend,
        "hypotheses": data.hypotheses,
        "factors_off": data.factors_off,
        "backtest": _backtest(data, variant),
        "quality": data.quality,
        "limits": data.limits,
        "unavailable": data.unavailable,
    }


def render_html(payload: Mapping[str, object]) -> str:
    """Fill the template with one version's data."""
    template = TEMPLATE.read_text(encoding="utf-8")
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).translate(_JSON_ESCAPES)
    title = str(payload["title"]).translate(_JSON_ESCAPES)
    return template.replace(_TITLE_MARK, title, 1).replace(_DATA_MARK, data, 1)


def write_html(path: Path, html: str, *, private: bool) -> None:
    """Write the file atomically; a private file is readable by its owner only."""
    mode = _PRIVATE_FILE_MODE if private else _PUBLIC_FILE_MODE
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(html)
    os.chmod(temporary, mode)
    os.replace(temporary, path)
