"""Backtest: compare grades with exit labels for the same reference date.

Labels are read here and nowhere else. They never feed features, scores,
grades, or the distribution report.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

import rules
from dataset import Label
from rules import Grade
from scoring import EmployeeResult, ScoringResult

__all__ = ["BacktestResult", "FactorRatio", "GroupRate", "run_backtest"]

_RATE_DECIMALS: Final = 4


@dataclass(frozen=True, slots=True)
class GroupRate:
    """People, leavers among them, and the exit rate (None if there are no people)."""

    people: int
    leavers: int

    @property
    def exit_rate(self) -> float | None:
        """Leavers divided by people."""
        return round(self.leavers / self.people, _RATE_DECIMALS) if self.people else None

    def to_json(self) -> dict[str, float | int | None]:
        """Return plain data."""
        return {"people": self.people, "leavers": self.leavers, "exit_rate": self.exit_rate}


@dataclass(frozen=True, slots=True)
class FactorRatio:
    """Exit rate with a factor against the rate without it.

    People whose factor could not be judged belong to neither side.
    """

    factor_id: str
    factor: str
    with_factor: GroupRate
    without: GroupRate
    not_evaluated: int

    @property
    def ratio(self) -> float | None:
        """Exit rate with the factor divided by the rate without it; None if a side is empty."""
        rate_with, rate_without = self.with_factor.exit_rate, self.without.exit_rate
        if rate_with is None or not rate_without:
            return None
        return round(rate_with / rate_without, _RATE_DECIMALS)

    def to_json(self) -> dict[str, object]:
        """Return plain data."""
        return {
            "id": self.factor_id,
            "factor": self.factor,
            "with": self.with_factor.to_json(),
            "without": self.without.to_json(),
            "not_evaluated": self.not_evaluated,
            "ratio": self.ratio,
        }


@dataclass(frozen=True, slots=True)
class BacktestResult:
    """Grades compared with labels."""

    evaluated: GroupRate
    removed_other_exits: int
    missing_label: int
    per_grade: Mapping[Grade, GroupRate]
    leavers_caught: int
    factor_ratios: tuple[FactorRatio, ...]
    leavers_graded_low: tuple[str, ...]
    high_who_stayed: tuple[str, ...]

    @property
    def lift(self) -> float | None:
        """Exit rate among 상 divided by the base rate; None if there is no 상."""
        high_rate, base_rate = self.per_grade[Grade.HIGH].exit_rate, self.evaluated.exit_rate
        if high_rate is None or not base_rate:
            return None
        return round(high_rate / base_rate, _RATE_DECIMALS)

    @property
    def passed(self) -> bool | None:
        """Whether the lift reaches the pass line; None without a lift."""
        lift = self.lift
        return None if lift is None else lift >= rules.BACKTEST_LIFT_PASS

    @property
    def share_caught(self) -> float | None:
        """Leavers graded 상 or 중 divided by leavers."""
        leavers = self.evaluated.leavers
        return round(self.leavers_caught / leavers, _RATE_DECIMALS) if leavers else None

    @property
    def indicative_only(self) -> bool:
        """True when there are too few leavers to trust the rates."""
        return self.evaluated.leavers < rules.MIN_LEAVERS

    def to_json(self) -> dict[str, object]:
        """Return the backtest section of analysis.json."""
        return {
            "evaluated": self.evaluated.people,
            "removed_other_exits": self.removed_other_exits,
            "missing_label": self.missing_label,
            "leavers": self.evaluated.leavers,
            "base_rate": self.evaluated.exit_rate,
            "per_grade": {grade.value: rate.to_json() for grade, rate in self.per_grade.items()},
            "lift": self.lift,
            "pass_line": rules.BACKTEST_LIFT_PASS,
            "passed": self.passed,
            "leavers_caught": self.leavers_caught,
            "share_caught": self.share_caught,
            "factor_ratios": [ratio.to_json() for ratio in self.factor_ratios],
            "counterexamples": {
                "leavers_graded_low": list(self.leavers_graded_low),
                "high_who_stayed": list(self.high_who_stayed),
            },
            "indicative_only": self.indicative_only,
            "min_leavers": rules.MIN_LEAVERS,
        }


def _group(outcomes: Sequence[bool]) -> GroupRate:
    return GroupRate(people=len(outcomes), leavers=sum(outcomes))


def run_backtest(scoring: ScoringResult, labels: Mapping[str, Label], pseudonyms: Mapping[str, str]) -> BacktestResult:
    """Compare grades with labels.

    Evaluated people are the population minus those who left inside the window
    for another reason (left_any_90d = 1 and left = 0) and those with no label.
    """
    evaluated: list[tuple[EmployeeResult, bool]] = []
    removed_other_exits = 0
    missing_label = 0
    for result in scoring.employees:
        label = labels.get(result.employee_id)
        if label is None:
            missing_label += 1
        elif label.left_any and not label.left:
            removed_other_exits += 1
        else:
            evaluated.append((result, label.left))

    return BacktestResult(
        evaluated=_group([left for _, left in evaluated]),
        removed_other_exits=removed_other_exits,
        missing_label=missing_label,
        per_grade={grade: _group([left for r, left in evaluated if r.grade is grade]) for grade in Grade},
        leavers_caught=sum(1 for r, left in evaluated if left and r.grade in (Grade.HIGH, Grade.MEDIUM)),
        factor_ratios=_factor_ratios(scoring, evaluated),
        leavers_graded_low=tuple(
            sorted(pseudonyms[r.employee_id] for r, left in evaluated if left and r.grade is Grade.LOW)
        ),
        high_who_stayed=tuple(
            sorted(pseudonyms[r.employee_id] for r, left in evaluated if not left and r.grade is Grade.HIGH)
        ),
    )


def _factor_ratios(scoring: ScoringResult, evaluated: Sequence[tuple[EmployeeResult, bool]]) -> tuple[FactorRatio, ...]:
    ratios = []
    for summary in scoring.factors:
        if not summary.enabled:
            continue
        factor = summary.rule.factor
        with_factor = [left for r, left in evaluated if factor in r.fired]
        without = [left for r, left in evaluated if factor not in r.fired and factor not in r.not_evaluated]
        ratios.append(
            FactorRatio(
                factor_id=factor.value,
                factor=summary.rule.name,
                with_factor=_group(with_factor),
                without=_group(without),
                not_evaluated=len(evaluated) - len(with_factor) - len(without),
            )
        )
    return tuple(ratios)
