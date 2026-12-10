"""Factors, scores, grades with the cap on 상, teams, and action directions."""

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Final

import rules
from dataset import Dataset, Employee
from features import EmployeeFeatures
from rules import FACTOR_RULES, Factor, FactorRule, Feature, Grade

__all__ = [
    "SMALL_TEAMS_ALL",
    "SMALL_TEAMS_SUFFIX",
    "EmployeeResult",
    "FactorSummary",
    "ScoringResult",
    "TeamResult",
    "action_directions",
    "factor_condition",
    "score_population",
]

SMALL_TEAMS_SUFFIX: Final = "(소규모 팀 합산)"
SMALL_TEAMS_ALL: Final = "소규모 조직 합산"
MIXED_DIVISIONS: Final = "여러 본부"


class FactorState(Enum):
    """Outcome of one factor for one employee."""

    FIRED = "fired"
    NOT_FIRED = "not_fired"
    NOT_EVALUATED = "not_evaluated"
    OFF = "off"


@dataclass(frozen=True, slots=True)
class EmployeeResult:
    """Score and grade of one employee. unit is the team name used for reporting."""

    employee_id: str
    unit: str
    division: str
    score: int
    grade: Grade
    grade_before_cap: Grade
    fired: tuple[Factor, ...]
    not_evaluated: tuple[Factor, ...]
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TeamResult:
    """Grade of one reporting team, possibly merged from small teams."""

    name: str
    division: str
    size: int
    merged_from: tuple[str, ...]
    counts: Mapping[Grade, int]
    grade: Grade
    main_factors: tuple[Factor, ...]


@dataclass(frozen=True, slots=True)
class FactorSummary:
    """How often a factor fired, overall and among 상."""

    rule: FactorRule
    enabled: bool
    off_reason: str | None
    count_all: int
    count_high: int
    not_evaluated: int


@dataclass(frozen=True, slots=True)
class ScoringResult:
    """Everything scoring produces."""

    employees: tuple[EmployeeResult, ...]
    teams: tuple[TeamResult, ...]
    factors: tuple[FactorSummary, ...]
    counts_before_cap: Mapping[Grade, int]
    counts_after_cap: Mapping[Grade, int]
    cap_limit: int
    caught: Mapping[Feature, int | None]
    warnings: tuple[str, ...]


def factor_condition(rule: FactorRule, features: EmployeeFeatures) -> bool | None:
    """Return whether the factor's condition holds, or None if its feature is missing."""
    if rule.feature is None:
        return None
    value = features.value(rule.feature)
    if value is None:
        return None
    match rule.factor:
        case Factor.OT_INCREASE:
            base = features.base_ot_mean or 0.0
            return value >= rules.OT_INCREASE_MIN_HOURS and value >= base * rules.OT_INCREASE_MIN_SHARE
        case Factor.OT_SUSTAINED:
            return value >= rules.OT_SUSTAINED_HOURS
        case Factor.RATING_DROP:
            return value < 0
        case Factor.EARLY_TENURE:
            return value < rules.EARLY_TENURE_MONTHS
        case Factor.PROMOTION_GAP:
            return value >= rules.PROMOTION_GAP_MONTHS
        case Factor.MANAGER_CHANGE:
            return None


def _reason(rule: FactorRule, features: EmployeeFeatures) -> str:
    match rule.factor:
        case Factor.OT_INCREASE:
            return (
                f"최근 {rules.LAST_MONTHS}개월 월평균 초과근무 {features.last_ot_mean:.1f}시간, "
                f"직전 {rules.BASE_MONTHS}개월 {features.base_ot_mean:.1f}시간보다 {features.ot_increase:.1f}시간 늘어남"
            )
        case Factor.OT_SUSTAINED:
            return f"최근 {rules.LAST_MONTHS}개월 월평균 초과근무 {features.last_ot_mean:.1f}시간"
        case Factor.RATING_DROP:
            return f"최근 확정 평가가 직전보다 {abs(features.rating_change or 0)}단계 낮아짐"
        case Factor.EARLY_TENURE:
            return f"근속 {features.tenure_months}개월"
        case Factor.PROMOTION_GAP:
            return f"마지막 승진 또는 입사 후 {features.months_since_promotion}개월"
        case Factor.MANAGER_CHANGE:
            return "관리자 변경"


def _evaluate(rule: FactorRule, features: EmployeeFeatures, factors_off: Mapping[Factor, str]) -> FactorState:
    if rule.factor in factors_off:
        return FactorState.OFF
    holds = factor_condition(rule, features)
    if holds is None:
        return FactorState.NOT_EVALUATED
    return FactorState.FIRED if holds else FactorState.NOT_FIRED


def _grade(score: int) -> Grade:
    if score >= rules.GRADE_HIGH_MIN:
        return Grade.HIGH
    if score >= rules.GRADE_MEDIUM_MIN:
        return Grade.MEDIUM
    return Grade.LOW


def _kept_high_levels(scores: Sequence[tuple[int, Grade]], cap_limit: int) -> set[int]:
    """Return the 상 score levels kept under the cap, taking whole levels from the top."""
    level_sizes = Counter(score for score, grade in scores if grade is Grade.HIGH)
    kept: set[int] = set()
    running = 0
    for level in sorted(level_sizes, reverse=True):
        if running + level_sizes[level] > cap_limit:
            break
        running += level_sizes[level]
        kept.add(level)
    return kept


def _units(employees: Sequence[Employee]) -> dict[str, tuple[str, str, tuple[str, ...]]]:
    """Map employee_id to (reporting team, division, merged team names)."""
    by_team: dict[tuple[str, str], list[str]] = defaultdict(list)
    for employee in employees:
        by_team[(employee.division, employee.team)].append(employee.employee_id)

    units: dict[str, tuple[str, str, tuple[str, ...]]] = {}
    small_by_division: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
    for (division, team), members in sorted(by_team.items()):
        if len(members) >= rules.MIN_TEAM_SIZE:
            units.update({member: (team, division, ()) for member in members})
        else:
            small_by_division[division].append((team, members))

    leftovers: list[tuple[str, str, list[str]]] = []
    for division, teams in sorted(small_by_division.items()):
        members = [member for _, team_members in teams for member in team_members]
        names = tuple(team for team, _ in teams)
        if len(members) >= rules.MIN_TEAM_SIZE:
            unit = f"{division}{SMALL_TEAMS_SUFFIX}"
            units.update({member: (unit, division, names) for member in members})
        else:
            leftovers.extend((division, team, team_members) for team, team_members in teams)

    if leftovers:
        divisions = {division for division, _, _ in leftovers}
        division = divisions.pop() if len(divisions) == 1 else MIXED_DIVISIONS
        names = tuple(team for _, team, _ in leftovers)
        for _, _, members in leftovers:
            units.update({member: (SMALL_TEAMS_ALL, division, names) for member in members})
    return units


def _team_grade(counts: Mapping[Grade, int], size: int) -> Grade:
    high = counts[Grade.HIGH] / size
    high_or_medium = (counts[Grade.HIGH] + counts[Grade.MEDIUM]) / size
    if high >= rules.TEAM_HIGH_SHARE:
        return Grade.HIGH
    if high >= rules.TEAM_MEDIUM_HIGH_SHARE or high_or_medium >= rules.TEAM_MEDIUM_HIGH_OR_MEDIUM_SHARE:
        return Grade.MEDIUM
    return Grade.LOW


_FACTOR_ORDER: Final = {rule.factor: index for index, rule in enumerate(FACTOR_RULES)}
_GRADE_ORDER: Final = {grade: index for index, grade in enumerate(Grade)}


def _teams(results: Sequence[EmployeeResult], merged: Mapping[str, tuple[str, ...]]) -> list[TeamResult]:
    members: dict[tuple[str, str], list[EmployeeResult]] = defaultdict(list)
    for result in results:
        members[(result.unit, result.division)].append(result)
    teams: list[TeamResult] = []
    for (unit, division), people in members.items():
        counts = {grade: sum(1 for p in people if p.grade is grade) for grade in Grade}
        factor_counts = Counter(factor for p in people for factor in p.fired)
        main = sorted(factor_counts, key=lambda f: (-factor_counts[f], _FACTOR_ORDER[f]))
        teams.append(
            TeamResult(
                name=unit,
                division=division,
                size=len(people),
                merged_from=merged.get(unit, ()),
                counts=counts,
                grade=_team_grade(counts, len(people)),
                main_factors=tuple(main[: rules.MAIN_FACTORS_PER_TEAM]),
            )
        )
    teams.sort(key=lambda t: (_GRADE_ORDER[t.grade], -t.counts[Grade.HIGH] / t.size, t.division, t.name))
    return teams


def score_population(dataset: Dataset, features: Mapping[str, EmployeeFeatures]) -> ScoringResult:
    """Score and grade every employee, apply the cap on 상, and grade teams."""
    units = _units(dataset.employees)
    staged: list[tuple[Employee, int, Grade, list[Factor], list[Factor], list[str]]] = []
    for employee in dataset.employees:
        employee_features = features[employee.employee_id]
        fired: list[Factor] = []
        not_evaluated: list[Factor] = []
        reasons: list[str] = []
        for rule in FACTOR_RULES:
            state = _evaluate(rule, employee_features, dataset.factors_off)
            if state is FactorState.FIRED:
                fired.append(rule.factor)
                reasons.append(_reason(rule, employee_features))
            elif state is FactorState.NOT_EVALUATED:
                not_evaluated.append(rule.factor)
        score = sum(rules.RULE_BY_FACTOR[factor].points for factor in fired)
        staged.append((employee, score, _grade(score), fired, not_evaluated, reasons))

    cap_limit = math.floor(rules.HIGH_CAP_SHARE * len(staged))
    kept = _kept_high_levels([(score, grade) for _, score, grade, *_ in staged], cap_limit)
    results: list[EmployeeResult] = []
    for employee, score, before, fired, not_evaluated, reasons in staged:
        after = Grade.MEDIUM if before is Grade.HIGH and score not in kept else before
        unit, division, _ = units[employee.employee_id]
        results.append(
            EmployeeResult(
                employee_id=employee.employee_id,
                unit=unit,
                division=division,
                score=score,
                grade=after,
                grade_before_cap=before,
                fired=tuple(fired),
                not_evaluated=tuple(not_evaluated),
                reasons=tuple(reasons),
            )
        )

    merged = {unit: names for unit, _, names in units.values() if names}
    teams = _teams(results, merged)
    warnings = tuple(
        f"'{team.name}'은 {team.size}명으로 최소 인원 {rules.MIN_TEAM_SIZE}명보다 적어, 숫자로 개인이 드러날 수 있습니다."
        for team in teams
        if team.size < rules.MIN_TEAM_SIZE
    )
    return ScoringResult(
        employees=tuple(results),
        teams=tuple(teams),
        factors=_factor_summaries(results, dataset.factors_off),
        counts_before_cap=Counter(r.grade_before_cap for r in results),
        counts_after_cap=Counter(r.grade for r in results),
        cap_limit=cap_limit,
        caught=_caught(features),
        warnings=warnings,
    )


def _factor_summaries(results: Sequence[EmployeeResult], factors_off: Mapping[Factor, str]) -> tuple[FactorSummary, ...]:
    return tuple(
        FactorSummary(
            rule=rule,
            enabled=rule.factor not in factors_off,
            off_reason=factors_off.get(rule.factor),
            count_all=sum(1 for r in results if rule.factor in r.fired),
            count_high=sum(1 for r in results if rule.factor in r.fired and r.grade is Grade.HIGH),
            not_evaluated=sum(1 for r in results if rule.factor in r.not_evaluated),
        )
        for rule in FACTOR_RULES
    )


def _caught(features: Mapping[str, EmployeeFeatures]) -> dict[Feature, int | None]:
    """Count how many people each threshold catches, whether or not the factor is on."""
    caught: dict[Feature, int | None] = dict.fromkeys(Feature)
    for rule in FACTOR_RULES:
        if rule.feature is not None:
            caught[rule.feature] = sum(1 for f in features.values() if factor_condition(rule, f))
    return caught


def action_directions(scoring: ScoringResult) -> list[dict[str, object]]:
    """One direction per factor that fired, with the teams where it is most common."""
    actions: list[dict[str, object]] = []
    team_members: dict[tuple[str, str], list[EmployeeResult]] = defaultdict(list)
    for result in scoring.employees:
        team_members[(result.unit, result.division)].append(result)
    for summary in scoring.factors:
        if summary.count_all == 0:
            continue
        factor = summary.rule.factor
        shares = []
        for (unit, _), people in team_members.items():
            count = sum(1 for p in people if factor in p.fired)
            if count:
                shares.append((-count / len(people), -count, unit))
        actions.append(
            {
                "factor": summary.rule.name,
                "direction": summary.rule.direction,
                "teams": [unit for _, _, unit in sorted(shares)[: rules.ACTION_TEAMS_PER_FACTOR]],
            }
        )
    return actions
