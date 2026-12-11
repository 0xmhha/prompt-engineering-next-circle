"""Pseudonyms and result files: the analysis JSON, the result workbook, private/id_map.csv.

Every file in result/ carries the run stem in its name: the reference date, and
while the plugin is below 1.0.0 also the plugin version (RunNames). A repeated
development run of the same stem adds -r<N> instead of replacing the earlier run
(choose_run_names).

Result files carry pseudonyms only. The pseudonym-to-employee map goes to
private/, which only HR opens.
"""

import csv
import hashlib
import json
import os
import random
import re
import shutil
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Final

import rules
from backtest import BacktestResult
from dataset import DataQuality, Dataset
from errors import InputRejected
from features import STAT_KEYS, EmployeeFeatures, FeatureStats, MonthlyOvertime
from rules import Factor, Feature, Grade
from scoring import EmployeeResult, ScoringResult, TeamResult, action_directions
from xlsx_io import CellValue, write_workbook

__all__ = [
    "PLUGIN_MANIFEST",
    "RunNames",
    "ensure_outside_plugin",
    "is_script_written",
    "plugin_version",
    "version_tag",
    "ID_MAP_FILE",
    "PRIVATE_DIR",
    "RESULT_DIR",
    "INDICATOR_SHEET",
    "INFO_SHEET",
    "TEAM_METRIC_SHEET",
    "TREND_SHEET",
    "assign_pseudonyms",
    "tie_keys",
    "build_analysis",
    "RunResults",
    "choose_run_names",
    "run_folder_for",
    "to_json_text",
    "write_run",
]

SCHEMA_VERSION: Final = 1
RESULT_DIR: Final = "result"
PRIVATE_DIR: Final = "private"
ANALYSIS_PREFIX: Final = "analysis_"
WORKBOOK_PREFIX: Final = "hr_attrition_risk_"
SUMMARY_PREFIX: Final = "summary_"
ID_MAP_FILE: Final = "id_map.csv"
_DEV_MAJOR: Final = "0"
# A repeated development run of one stem goes to <stem>-r<N>/; the first repeat is -r2 (D-27).
_FIRST_REPEAT: Final = 2
PSEUDONYM_PREFIX: Final = "P-"
_MIN_PSEUDONYM_DIGITS: Final = 3
_PRIVATE_FILE_MODE: Final = 0o600
_PRIVATE_DIR_MODE: Final = 0o700
_GRADE_ORDER: Final = {grade: index for index, grade in enumerate(Grade)}
_DECIMALS: Final = 2

# Sheets the dashboard reads. Their names are a contract with make_dashboard.
INFO_SHEET: Final = "분석 정보"
INDICATOR_SHEET: Final = "직원별 지표"
TEAM_METRIC_SHEET: Final = "조직 지표"
TREND_SHEET: Final = "월별 초과근무"
COMPANY_MEAN_PREFIX: Final = "전사 평균 "
LIMIT_LABEL: Final = "한계"
# Features shown per employee beside the company mean: the ones behind the factors.
SHOWN_FEATURES: Final = (
    Feature.LAST_OT_MEAN,
    Feature.OT_INCREASE,
    Feature.RATING_CHANGE,
    Feature.TENURE_MONTHS,
    Feature.MONTHS_SINCE_PROMOTION,
)
# Factors whose share per team the heatmap shows, beside the two overtime means.
SHARE_FACTORS: Final = (Factor.RATING_DROP, Factor.EARLY_TENURE, Factor.PROMOTION_GAP)
_NOT_JUDGED: Final = {
    Feature.LAST_OT_MEAN: f"최근 {rules.LAST_MONTHS}개월 중 근태가 {rules.MIN_LAST_MONTHS}개월 미만",
    Feature.OT_INCREASE: f"직전 {rules.BASE_MONTHS}개월 중 근태가 {rules.MIN_BASE_MONTHS}개월 미만이거나 최근 근태 부족",
    Feature.RATING_CHANGE: "확정 평가가 2회 미만",
    Feature.MONTHS_SINCE_PROMOTION: "인사 발령 시트가 입력에 없음",
}

_LIMITS: Final = (
    "가중치와 기준값은 판단으로 정한 값이며, 데이터에 맞춰 조정한 값이 아닙니다.",
    "요인은 퇴사와 함께 나타나는 신호일 뿐, 퇴사의 원인이 아닙니다.",
    "결측이나 데이터 부재로 꺼진 요인이 있으면, 모든 직원의 점수가 그만큼 낮게 나옵니다.",
    "가명ID는 실행할 때마다 바뀌므로, 개인별 월간 변화는 추적하지 않습니다.",
    "합성 데이터라면 백테스트는 실제 예측력이 아니라, 데이터를 만든 규칙과 얼마나 맞는지를 보여 줍니다.",
    "승진 정체는 휴직 기간을 함께 반영할 수 있어, 승진 공백으로만 보고합니다.",
)


def assign_pseudonyms(employee_ids: Sequence[str], rng: random.Random) -> dict[str, str]:
    """Give every employee a pseudonym P-001, P-002, ... in a random order.

    The pseudonym never depends on the employee number.
    """
    shuffled = list(employee_ids)
    rng.shuffle(shuffled)
    width = max(_MIN_PSEUDONYM_DIGITS, len(str(len(shuffled))))
    return {employee_id: f"{PSEUDONYM_PREFIX}{index:0{width}d}" for index, employee_id in enumerate(shuffled, start=1)}


PLUGIN_MANIFEST: Final = Path(".claude-plugin") / "plugin.json"


def plugin_version(start: Path) -> str | None:
    """Return the version in the nearest plugin.json at or above start, or None outside a plugin."""
    for candidate in (start.resolve(), *start.resolve().parents):
        manifest = candidate / PLUGIN_MANIFEST
        if manifest.is_file():
            version = json.loads(manifest.read_text(encoding="utf-8")).get("version")
            return str(version) if version else None
    return None


def version_tag(version: str | None) -> str:
    """Return "_v<version>" while the plugin is in development (0.x), else "".

    Development runs keep the version in every name so results of successive
    versions sit side by side for comparison; 1.0.0 drops it.
    """
    if version is None or version.split(".", 1)[0] != _DEV_MAJOR:
        return ""
    return f"_v{version}"


@dataclass(frozen=True, slots=True)
class RunNames:
    """Names of one run: the folder <stem>/ and every file in result/."""

    reference_date: date
    tag: str
    repeat: int = 1

    @property
    def stem(self) -> str:
        """<reference date>, plus _v<version> in development, plus -r<N> for a repeated run."""
        suffix = f"-r{self.repeat}" if self.repeat >= _FIRST_REPEAT else ""
        return f"{self.reference_date.isoformat()}{self.tag}{suffix}"

    @property
    def analysis(self) -> str:
        """File name of the analysis JSON."""
        return f"{ANALYSIS_PREFIX}{self.stem}.json"

    @property
    def workbook(self) -> str:
        """File name of the result workbook."""
        return f"{WORKBOOK_PREFIX}{self.stem}.xlsx"

    @property
    def summary(self) -> str:
        """File name of the Korean report."""
        return f"{SUMMARY_PREFIX}{self.stem}.md"

    @classmethod
    def from_analysis_file(cls, name: str) -> "RunNames":
        """Rebuild the names from an analysis file name.

        Everything after the date, -r<N> included, is kept in tag, so the stem
        and every file name come back unchanged.

        Raises:
            InputRejected: the name does not follow analysis_<date>[_v<version>][-r<N>].json.
        """
        stem = name.removeprefix(ANALYSIS_PREFIX).removesuffix(".json")
        try:
            reference = date.fromisoformat(stem[:10])
        except ValueError as err:
            raise InputRejected(f"'{name}' is not an analysis file of this skill.") from err
        return cls(reference, stem[10:])


def is_script_written(name: str) -> bool:
    """True for the files analyze writes into result/: the analysis JSON and the workbook."""
    return (name.startswith(ANALYSIS_PREFIX) and name.endswith(".json")) or (
        name.startswith(WORKBOOK_PREFIX) and name.endswith(".xlsx")
    )


def ensure_outside_plugin(folder: Path) -> None:
    """Stop if the folder is inside a Claude Code plugin.

    Raises:
        InputRejected: the folder is the plugin folder or lies inside one.
    """
    resolved = folder.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / PLUGIN_MANIFEST).is_file():
            raise InputRejected(
                f"Output folder '{resolved}' is inside the plugin folder '{candidate}'. "
                "Installing the plugin copies that folder, results included, into the plugin cache. "
                "Run from the repository root, or pass an output folder outside the plugin."
            )


def choose_run_names(out_root: Path, names: RunNames, overwrite: bool) -> RunNames:
    """Return the names of the run to write: <stem>/, or <stem>-r<N>/ for a repeated development run.

    While the plugin is 0.x (the names carry a version tag), an existing <stem>/
    is kept and the run goes to <stem>-r<N>/, N one more than the largest existing
    repeat, so earlier runs stay for comparison (D-27). Numbers are never reused.
    overwrite replaces <stem>/ itself. A released run has no repeats: an existing
    run folder stops it unless overwrite (D-20).

    Raises:
        InputRejected: a released run's folder exists and overwrite is False.
    """
    run_folder = run_folder_for(out_root, names)
    if overwrite or not run_folder.exists():
        return names
    if not names.tag:
        raise InputRejected(
            f"Run folder '{run_folder}' already exists. Ask the user, then rerun with --overwrite to replace it."
        )
    return replace(names, repeat=max(_largest_repeat(out_root, names.stem), 1) + 1)


def _largest_repeat(out_root: Path, stem: str) -> int:
    """Return the largest N among the <stem>-r<N> folders in out_root, or 0."""
    pattern = re.compile(re.escape(stem) + r"-r(\d+)")
    numbers = [int(match.group(1)) for child in out_root.iterdir() if child.is_dir() and (match := pattern.fullmatch(child.name))]
    return max(numbers, default=0)


# --- analysis.json -----------------------------------------------------------


def _grade_counts(counts: Mapping[Grade, int]) -> dict[str, int]:
    return {grade.value: counts.get(grade, 0) for grade in Grade}


def _person(result: EmployeeResult, pseudonyms: Mapping[str, str]) -> dict[str, object]:
    return {
        "pseudonym": pseudonyms[result.employee_id],
        "team": result.unit,
        "division": result.division,
        "score": result.score,
        "grade": result.grade.value,
        "grade_before_cap": result.grade_before_cap.value,
        "factors": [rules.RULE_BY_FACTOR[f].name for f in result.fired],
        "reasons": list(result.reasons),
    }


def _team(team: TeamResult) -> dict[str, object]:
    return {
        "team": team.name,
        "division": team.division,
        "size": team.size,
        "merged_from": list(team.merged_from),
        "counts": _grade_counts(team.counts),
        "grade": team.grade.value,
        "main_factors": [rules.RULE_BY_FACTOR[f].name for f in team.main_factors],
    }


def tie_keys(
    employees: Sequence[EmployeeResult], features: Mapping[str, EmployeeFeatures], reference_date: date
) -> dict[str, str]:
    """Return the key that orders people with the same score and grade (D-29).

    The key hashes the reference date and only what the shared result files
    already show about the person: team, division, grades, factors, reasons, and
    the shown indicator values. The same input then gives the same content in
    every run, and the order adds nothing to what the rows show. A key built from
    the employee number would let anyone holding the numbers match rows to people.
    People whose shared content is identical stay in pseudonym order, which
    changes nothing visible. The keys are never written.
    """
    keys: dict[str, str] = {}
    for r in employees:
        person = features[r.employee_id]
        shown = [
            reference_date.isoformat(), r.unit, r.division, r.score, r.grade.value, r.grade_before_cap.value,
            [rules.RULE_BY_FACTOR[f].name for f in r.fired], list(r.reasons),
            [_round(person.value(f)) for f in SHOWN_FEATURES],
        ]  # fmt: skip
        keys[r.employee_id] = hashlib.sha256(json.dumps(shown, ensure_ascii=False).encode("utf-8")).hexdigest()
    return keys


def _ranked(
    results: Sequence[EmployeeResult], pseudonyms: Mapping[str, str], ties: Mapping[str, str]
) -> list[EmployeeResult]:
    return sorted(
        results, key=lambda r: (-r.score, _GRADE_ORDER[r.grade], ties[r.employee_id], pseudonyms[r.employee_id])
    )


def _limits(backtest: BacktestResult | None) -> list[str]:
    limits = list(_LIMITS)
    if backtest is None:
        limits.append("퇴사 기록이 없어, 점수를 실제 퇴사와 비교하지 못했습니다.")
    elif backtest.indicative_only:
        limits.append(
            f"퇴사자가 {backtest.evaluated.leavers}명으로 {rules.MIN_LEAVERS}명보다 적어, 백테스트는 참고용입니다."
        )
    return limits


def build_analysis(
    dataset: Dataset,
    quality: DataQuality,
    distribution: Sequence[FeatureStats],
    scoring: ScoringResult,
    backtest: BacktestResult | None,
    pseudonyms: Mapping[str, str],
    ties: Mapping[str, str],
    names: RunNames,
) -> dict[str, object]:
    """Assemble the analysis JSON: everything the report needs, with pseudonyms only."""
    ranked = _ranked(scoring.employees, pseudonyms, ties)
    data_quality = quality.to_json()
    data_quality["warnings"] = [*quality.warnings, *scoring.warnings]
    return {
        "schema_version": SCHEMA_VERSION,
        "reference_date": dataset.reference_date.isoformat(),
        "window_days": rules.WINDOW_DAYS,
        "event": rules.EVENT,
        "rules": rules.rules_snapshot(),
        "population": {
            "employees": len(dataset.employees),
            "teams": len(scoring.teams),
            "divisions": len({e.division for e in dataset.employees}),
        },
        "data_quality": data_quality,
        "feature_distribution": {stats.feature.value: stats.to_json() for stats in distribution},
        "grades": {
            "before_cap": _grade_counts(scoring.counts_before_cap),
            "after_cap": _grade_counts(scoring.counts_after_cap),
            "cap_limit": scoring.cap_limit,
        },
        "factors": [
            {
                "id": s.rule.factor.value,
                "name": s.rule.name,
                "points": s.rule.points,
                "enabled": s.enabled,
                "off_reason": s.off_reason,
                "count_all": s.count_all,
                "count_high": s.count_high,
                "not_evaluated": s.not_evaluated,
            }
            for s in scoring.factors
        ],
        "teams": [_team(team) for team in scoring.teams],
        "high_risk": [_person(r, pseudonyms) for r in ranked if r.grade is Grade.HIGH],
        "medium_risk_top": [_person(r, pseudonyms) for r in ranked if r.grade is Grade.MEDIUM][: rules.MEDIUM_TOP_N],
        "backtest": backtest.to_json() if backtest is not None else None,
        "actions": action_directions(scoring),
        "limits": _limits(backtest),
        "result_files": {
            "workbook": f"{RESULT_DIR}/{names.workbook}",
            "summary": f"{RESULT_DIR}/{names.summary}",
            "note": "The full per-employee list is in the workbook sheet 직원별 위험도.",
        },
    }


# --- result workbook ---------------------------------------------------------

Rows = list[list[CellValue]]


def _join(items: Sequence[object]) -> str:
    return ", ".join(str(item) for item in items)


def _employee_rows(scoring: ScoringResult, pseudonyms: Mapping[str, str], ties: Mapping[str, str]) -> Rows:
    rows: Rows = [["가명ID", "조직", "본부", "점수", "등급", "상한 적용 전 등급", "요인", "판단 근거"]]
    for r in _ranked(scoring.employees, pseudonyms, ties):
        rows.append(
            [
                pseudonyms[r.employee_id],
                r.unit,
                r.division,
                r.score,
                r.grade.value,
                r.grade_before_cap.value,
                _join(rules.RULE_BY_FACTOR[f].name for f in r.fired),
                "; ".join(r.reasons),
            ]
        )
    return rows


def _team_rows(scoring: ScoringResult) -> Rows:
    rows: Rows = [["조직", "본부", "인원", "상", "중", "하", "등급", "주요 요인", "합산된 팀"]]
    for t in scoring.teams:
        counts = _grade_counts(t.counts)
        rows.append(
            [
                t.name,
                t.division,
                t.size,
                counts["상"],
                counts["중"],
                counts["하"],
                t.grade.value,
                _join(rules.RULE_BY_FACTOR[f].name for f in t.main_factors),
                _join(t.merged_from),
            ]
        )
    return rows


def _backtest_rows(backtest: BacktestResult | None) -> Rows:
    if backtest is None:
        return [["항목", "값"], ["백테스트", "퇴사 기록 없음: 점수를 실제 퇴사와 비교하지 않았습니다."]]
    passed = {True: "통과", False: "미달", None: "판단 불가(상 등급 없음)"}[backtest.passed]
    rows: Rows = [
        ["항목", "값"],
        ["평가 대상", backtest.evaluated.people],
        ["다른 사유 퇴사로 제외", backtest.removed_other_exits],
        ["퇴사 기록이 없어 제외", backtest.missing_label],
        ["퇴사자", backtest.evaluated.leavers],
        ["전체 퇴사율", backtest.evaluated.exit_rate],
        ["lift", backtest.lift],
        ["통과선", rules.BACKTEST_LIFT_PASS],
        ["통과 여부", passed],
        ["상·중으로 잡은 퇴사자", backtest.leavers_caught],
        ["상·중으로 잡은 퇴사자 비율", backtest.share_caught],
        ["참고용(퇴사자 부족)", "예" if backtest.indicative_only else "아니오"],
        [],
        ["등급", "인원", "퇴사자", "퇴사율"],
    ]
    rows.extend([g.value, r.people, r.leavers, r.exit_rate] for g, r in backtest.per_grade.items())
    rows.extend([[], ["요인", "있음 인원", "있음 퇴사자", "없음 인원", "없음 퇴사자", "판정 못 함", "상대위험도(RR)"]])
    rows.extend(
        [
            f.factor,
            f.with_factor.people,
            f.with_factor.leavers,
            f.without.people,
            f.without.leavers,
            f.not_evaluated,
            f.ratio,
        ]
        for f in backtest.factor_ratios
    )
    rows.extend(
        [
            [],
            ["반례", "가명ID"],
            ["하 등급 퇴사자", _join(backtest.leavers_graded_low)],
            ["상 등급 잔류자", _join(backtest.high_who_stayed)],
        ]
    )
    return rows


def _quality_rows(quality: DataQuality, warnings: Sequence[str]) -> Rows:
    rows: Rows = [
        ["항목", "값"],
        ["사용한 시트", _join(quality.sheets_used)],
        ["무시한 시트", _join(quality.sheets_ignored)],
        ["거부한 시트", _join(quality.sheets_refused)],
        ["있지만 읽지 않은 보호 속성", _join(quality.protected_present_not_used)],
    ]
    for sheet, shares in quality.missing_share.items():
        rows.extend([f"결측 비율: {sheet}.{column}", share] for column, share in shares.items())
    rows.extend([f"꺼진 요인: {item['id']} {item['name']}", item["reason"]] for item in quality.factors_off)
    counted = (("잘못된 행", quality.invalid_rows), ("중복 행", quality.duplicates), ("기준일 이후라 뺀 행", quality.rows_cut))
    for label, counts in counted:
        rows.extend([f"{label}: {sheet}", count] for sheet, count in counts.items())
    rows.append([f"최근 {rules.LAST_MONTHS}개월 근태 없음", quality.coverage["no_recent_attendance"]])
    rows.append(["확정 평가 2건 미만", quality.coverage["fewer_than_two_reviews"]])
    rows.extend(["경고", warning] for warning in warnings)
    return rows


def _distribution_rows(distribution: Sequence[FeatureStats]) -> Rows:
    rows: Rows = [["특성값ID", "특성값", "인원", "최소", "p25", "p50", "p75", "p90", "최대", "기준에 걸린 인원"]]
    for stats in distribution:
        rows.append(
            [
                stats.feature.value,
                rules.FEATURE_NAMES[stats.feature],
                stats.n,
                *(stats.percentiles[key] for key in STAT_KEYS),
                stats.caught_by_threshold,
            ]
        )
    return rows


def _rules_rows() -> Rows:
    rows: Rows = [["항목", "값"], ["규칙 버전", rules.RULES_VERSION], ["예측 대상", rules.EVENT]]
    rows.extend(
        [f"{rule.factor.value} {rule.name}", f"+{rule.points}점: {rules.threshold_text(rule)}"]
        for rule in rules.FACTOR_RULES
    )
    rows.extend(
        [
            ["상 등급 최소 점수", rules.GRADE_HIGH_MIN],
            ["중 등급 최소 점수", rules.GRADE_MEDIUM_MIN],
            ["상 등급 상한 비율", rules.HIGH_CAP_SHARE],
            ["조직 최소 인원", rules.MIN_TEAM_SIZE],
            ["조직 상: 상 비율 이상", rules.TEAM_HIGH_SHARE],
            ["조직 중: 상 비율 이상", rules.TEAM_MEDIUM_HIGH_SHARE],
            ["조직 중: 상+중 비율 이상", rules.TEAM_MEDIUM_HIGH_OR_MEDIUM_SHARE],
            ["백테스트 통과선(lift)", rules.BACKTEST_LIFT_PASS],
            ["백테스트 최소 퇴사자", rules.MIN_LEAVERS],
            ["요인을 끄는 결측 비율", rules.MAX_MISSING_SHARE],
        ]
    )
    return rows


# --- writing -----------------------------------------------------------------

# Containers that fit on one line are written inline, so analysis.json stays
# short enough for Claude to read in one pass.
_INLINE_WIDTH: Final = 100
_INDENT: Final = "  "


def _inline(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def to_json_text(value: object, depth: int = 0) -> str:
    """Return JSON with nested containers expanded and short flat ones kept on one line."""
    if not isinstance(value, dict | list) or not value:
        return _inline(value)
    items = value.values() if isinstance(value, dict) else value
    flat = not any(isinstance(item, dict | list) and item for item in items)
    if flat and len(_inline(value)) <= _INLINE_WIDTH:
        return _inline(value)
    pad = _INDENT * (depth + 1)
    if isinstance(value, dict):
        lines = [f"{pad}{_inline(key)}: {to_json_text(item, depth + 1)}" for key, item in value.items()]
        return "{\n" + ",\n".join(lines) + "\n" + _INDENT * depth + "}"
    lines = [f"{pad}{to_json_text(item, depth + 1)}" for item in value]
    return "[\n" + ",\n".join(lines) + "\n" + _INDENT * depth + "]"


def _round(value: float | None) -> float | None:
    return round(value, _DECIMALS) if value is not None else None


def _info_rows(
    reference_date: date,
    scoring: ScoringResult,
    backtest: BacktestResult | None,
    features: Mapping[str, EmployeeFeatures],
) -> Rows:
    rows: Rows = [
        ["항목", "값"],
        ["기준일", reference_date.isoformat()],
        ["예측 대상", f"기준일 다음 날부터 {rules.WINDOW_DAYS}일 안의 자발적 퇴사"],
        ["재직자", len(scoring.employees)],
        ["조직", len(scoring.teams)],
        ["본부", len({e.division for e in scoring.employees})],
        ["규칙 버전", rules.RULES_VERSION],
    ]
    for feature in SHOWN_FEATURES:
        mean = _mean([person.value(feature) for person in features.values()])
        rows.append([f"{COMPANY_MEAN_PREFIX}{feature.value} {rules.FEATURE_NAMES[feature]}", mean])
    rows.extend([LIMIT_LABEL, item] for item in _limits(backtest))
    return rows


def _indicator_rows(
    scoring: ScoringResult,
    features: Mapping[str, EmployeeFeatures],
    pseudonyms: Mapping[str, str],
    ties: Mapping[str, str],
) -> Rows:
    header: list[CellValue] = ["가명ID", "조직", "본부"]
    header.extend(f"{f.value} {rules.FEATURE_NAMES[f]}" for f in SHOWN_FEATURES)
    header.append("판정 못 한 지표")
    rows: Rows = [header]
    for r in _ranked(scoring.employees, pseudonyms, ties):
        person = features[r.employee_id]
        values = [person.value(f) for f in SHOWN_FEATURES]
        missing = [f"{f.value}: {_NOT_JUDGED[f]}" for f, v in zip(SHOWN_FEATURES, values, strict=True) if v is None]
        rows.append([pseudonyms[r.employee_id], r.unit, r.division, *(_round(v) for v in values), "; ".join(missing)])
    return rows


def _mean(values: Sequence[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return _round(statistics.fmean(present)) if present else None


def _metric_row(
    label: str, division: str, members: Sequence[EmployeeResult], features: Mapping[str, EmployeeFeatures],
    enabled: frozenset[Factor],
) -> list[CellValue]:
    row: list[CellValue] = [label, division, len(members)]
    for feature in (Feature.LAST_OT_MEAN, Feature.OT_INCREASE):
        row.append(_mean([features[m.employee_id].value(feature) for m in members]))
    for factor in SHARE_FACTORS:
        judged = [m for m in members if factor not in m.not_evaluated]
        if factor not in enabled or not judged:
            row.append(None)
            continue
        row.append(_round(sum(factor in m.fired for m in judged) / len(judged)))
    flagged = sum(m.grade in (Grade.HIGH, Grade.MEDIUM) for m in members)
    row.append(_round(flagged / len(members)) if members else None)
    return row


def _team_metric_rows(scoring: ScoringResult, features: Mapping[str, EmployeeFeatures]) -> Rows:
    enabled = frozenset(s.rule.factor for s in scoring.factors if s.enabled)
    header: list[CellValue] = ["조직", "본부", "인원"]
    header.extend(f"평균 {rules.FEATURE_NAMES[f]}" for f in (Feature.LAST_OT_MEAN, Feature.OT_INCREASE))
    header.extend(f"{rules.RULE_BY_FACTOR[f].name} 비율" for f in SHARE_FACTORS)
    header.append("상·중 비율")
    rows: Rows = [header, _metric_row(rules.COMPANY_ROW, "", scoring.employees, features, enabled)]
    for team in scoring.teams:
        members = [m for m in scoring.employees if m.unit == team.name and m.division == team.division]
        rows.append(_metric_row(team.name, team.division, members, features, enabled))
    return rows


def _trend_rows(trend: Sequence[MonthlyOvertime]) -> Rows:
    rows: Rows = [["조직", "본부", "월", "인원", "월평균 초과근무(시간)"]]
    rows.extend([t.unit, t.division, str(t.month), t.people, t.mean] for t in trend)
    return rows


def _write_id_map(path: Path, pseudonyms: Mapping[str, str]) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, _PRIVATE_FILE_MODE)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["pseudonym", "employee_id"])
        writer.writerows(sorted((p, e) for e, p in pseudonyms.items()))
    os.chmod(path, _PRIVATE_FILE_MODE)


@dataclass(frozen=True, slots=True)
class RunResults:
    """Everything one analyze run writes."""

    quality: DataQuality
    distribution: tuple[FeatureStats, ...]
    scoring: ScoringResult
    backtest: BacktestResult | None
    pseudonyms: Mapping[str, str]
    analysis: Mapping[str, object]
    features: Mapping[str, EmployeeFeatures]
    trend: tuple[MonthlyOvertime, ...]
    reference_date: date
    names: RunNames
    ties: Mapping[str, str]


def write_run(run_folder: Path, results: RunResults) -> None:
    """Write the analysis JSON and the result workbook to result/, and private/id_map.csv.

    An existing result/ and private/ are replaced; choose_run_names decides
    beforehand whether that is allowed.
    """
    result_dir = run_folder / RESULT_DIR
    private_dir = run_folder / PRIVATE_DIR
    for folder in (result_dir, private_dir):
        if folder.exists():
            shutil.rmtree(folder)
    result_dir.mkdir(parents=True)
    private_dir.mkdir(mode=_PRIVATE_DIR_MODE)

    (result_dir / results.names.analysis).write_text(to_json_text(results.analysis) + "\n", encoding="utf-8")
    warnings = [*results.quality.warnings, *results.scoring.warnings]
    write_workbook(
        result_dir / results.names.workbook,
        [
            ("직원별 위험도", _employee_rows(results.scoring, results.pseudonyms, results.ties)),
            ("조직별 위험도", _team_rows(results.scoring)),
            ("백테스트", _backtest_rows(results.backtest)),
            ("데이터 품질", _quality_rows(results.quality, warnings)),
            ("분포 보고", _distribution_rows(results.distribution)),
            ("점수 규칙", _rules_rows()),
            (INFO_SHEET, _info_rows(results.reference_date, results.scoring, results.backtest, results.features)),
            (INDICATOR_SHEET, _indicator_rows(results.scoring, results.features, results.pseudonyms, results.ties)),
            (TEAM_METRIC_SHEET, _team_metric_rows(results.scoring, results.features)),
            (TREND_SHEET, _trend_rows(results.trend)),
        ],
    )
    _write_id_map(private_dir / ID_MAP_FILE, results.pseudonyms)


def run_folder_for(out_root: Path, names: RunNames) -> Path:
    """Return <output root>/<stem>."""
    return out_root / names.stem
