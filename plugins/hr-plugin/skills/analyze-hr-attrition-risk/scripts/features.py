"""Per-employee features (F-1 to F-6) and the distribution report.

Labels never reach this module: features come from the cut dataset only.
"""

import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final

import rules
from dataset import Dataset, YearMonth, full_months
from rules import Feature

__all__ = [
    "STAT_KEYS",
    "EmployeeFeatures",
    "FeatureStats",
    "MonthlyOvertime",
    "compute_features",
    "distribution_report",
    "monthly_overtime",
]

_PERCENTILES: Final = (25, 50, 75, 90)
STAT_KEYS: Final = ("min", *(f"p{p}" for p in _PERCENTILES), "max")
_DECIMALS: Final = 2


@dataclass(frozen=True, slots=True)
class EmployeeFeatures:
    """Features of one employee. None means the feature is missing."""

    employee_id: str
    last_ot_mean: float | None
    base_ot_mean: float | None
    ot_increase: float | None
    rating_change: int | None
    tenure_months: int
    months_since_promotion: int | None

    def value(self, feature: Feature) -> float | None:
        """Return the value of one feature."""
        values: dict[Feature, float | None] = {
            Feature.LAST_OT_MEAN: self.last_ot_mean,
            Feature.BASE_OT_MEAN: self.base_ot_mean,
            Feature.OT_INCREASE: self.ot_increase,
            Feature.RATING_CHANGE: self.rating_change,
            Feature.TENURE_MONTHS: self.tenure_months,
            Feature.MONTHS_SINCE_PROMOTION: self.months_since_promotion,
        }
        return values[feature]


def _window_mean(hours: Mapping[YearMonth, float], months: Sequence[YearMonth], minimum: int) -> float | None:
    present = [hours[month] for month in months if month in hours]
    return statistics.fmean(present) if len(present) >= minimum else None


def compute_features(dataset: Dataset) -> dict[str, EmployeeFeatures]:
    """Compute every feature for every employee in the population, keyed by employee_id."""
    hours: dict[str, dict[YearMonth, float]] = defaultdict(dict)
    for record in dataset.attendance:
        hours[record.employee_id][record.month] = record.overtime_hours
    reviews: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for review in dataset.reviews:
        reviews[review.employee_id].append((review.cycle_id, review.rank))
    last_clock: dict[str, list[date]] = defaultdict(list)
    for action in dataset.actions or ():
        if action.action_type in rules.PROMOTION_CLOCK_ACTIONS:
            last_clock[action.employee_id].append(action.effective_date)

    cutoff = dataset.cutoff_month
    last_months = [cutoff.shift(-offset) for offset in range(rules.LAST_MONTHS)]
    base_months = [cutoff.shift(-rules.LAST_MONTHS - offset) for offset in range(rules.BASE_MONTHS)]
    reference = dataset.reference_date

    result: dict[str, EmployeeFeatures] = {}
    for employee in dataset.employees:
        employee_hours = hours.get(employee.employee_id, {})
        last = _window_mean(employee_hours, last_months, rules.MIN_LAST_MONTHS)
        base = _window_mean(employee_hours, base_months, rules.MIN_BASE_MONTHS)
        ordered = sorted(reviews.get(employee.employee_id, []))
        rating_change = ordered[-1][1] - ordered[-2][1] if len(ordered) >= 2 else None
        since_promotion: int | None = None
        if dataset.actions is not None:
            clock_start = max(last_clock.get(employee.employee_id, []), default=employee.hire_date)
            since_promotion = full_months(clock_start, reference)
        result[employee.employee_id] = EmployeeFeatures(
            employee_id=employee.employee_id,
            last_ot_mean=last,
            base_ot_mean=base,
            ot_increase=last - base if last is not None and base is not None else None,
            rating_change=rating_change,
            tenure_months=full_months(employee.hire_date, reference),
            months_since_promotion=since_promotion,
        )
    return result


@dataclass(frozen=True, slots=True)
class FeatureStats:
    """Percentiles of one feature and how many people its threshold catches."""

    feature: Feature
    n: int
    percentiles: Mapping[str, float | None]
    caught_by_threshold: int | None

    def to_json(self) -> dict[str, object]:
        """Return plain data."""
        return {
            "name": rules.FEATURE_NAMES[self.feature],
            "n": self.n,
            **self.percentiles,
            "caught_by_threshold": self.caught_by_threshold,
        }


def _percentiles(values: Sequence[float]) -> dict[str, float | None]:
    if not values:
        return dict.fromkeys(STAT_KEYS)
    if len(values) == 1:
        return dict.fromkeys(STAT_KEYS, round(values[0], _DECIMALS))
    cuts = statistics.quantiles(values, n=100, method="inclusive")
    stats = {"min": values[0], **{f"p{p}": cuts[p - 1] for p in _PERCENTILES}, "max": values[-1]}
    return {key: round(value, _DECIMALS) for key, value in stats.items()}


def distribution_report(
    features: Mapping[str, EmployeeFeatures], caught: Mapping[Feature, int | None]
) -> tuple[FeatureStats, ...]:
    """Return percentiles of each feature and how many people its threshold catches.

    caught maps a feature to the number of people its factor's threshold catches,
    or None for a feature with no threshold.
    """
    report = []
    for feature in Feature:
        values = sorted(v for v in (f.value(feature) for f in features.values()) if v is not None)
        report.append(FeatureStats(feature, len(values), _percentiles(values), caught.get(feature)))
    return tuple(report)


@dataclass(frozen=True, slots=True)
class MonthlyOvertime:
    """Mean monthly overtime of one reporting team, or of everyone, in one month.

    mean is None when fewer than rules.MIN_TREND_PEOPLE people have a record,
    so a small team never shows one person's hours.
    """

    unit: str
    division: str
    month: YearMonth
    people: int
    mean: float | None


def monthly_overtime(dataset: Dataset, unit_of: Mapping[str, tuple[str, str]]) -> tuple[MonthlyOvertime, ...]:
    """Return mean overtime per reporting team and for everyone, for the months up to the cutoff.

    unit_of maps employee_id to (reporting team, division), as scoring reports them.
    Only months at or before the cutoff month are used, so nothing after the
    reference date reaches the trend.
    """
    months = [dataset.cutoff_month.shift(-offset) for offset in reversed(range(rules.TREND_MONTHS))]
    wanted = set(months)
    by_unit: dict[tuple[str, str], dict[YearMonth, list[float]]] = defaultdict(lambda: defaultdict(list))
    company: dict[YearMonth, list[float]] = defaultdict(list)
    for record in dataset.attendance:
        if record.month not in wanted or record.employee_id not in unit_of:
            continue
        by_unit[unit_of[record.employee_id]][record.month].append(record.overtime_hours)
        company[record.month].append(record.overtime_hours)

    def row(unit: str, division: str, month: YearMonth, hours: Sequence[float]) -> MonthlyOvertime:
        shown = round(statistics.fmean(hours), _DECIMALS) if len(hours) >= rules.MIN_TREND_PEOPLE else None
        return MonthlyOvertime(unit, division, month, len(hours), shown)

    rows = [row(rules.COMPANY_ROW, "", month, company.get(month, [])) for month in months]
    for unit, division in sorted(set(unit_of.values())):
        rows.extend(row(unit, division, month, by_unit[(unit, division)].get(month, [])) for month in months)
    return tuple(rows)
