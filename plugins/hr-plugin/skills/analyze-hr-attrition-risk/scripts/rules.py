"""Scoring rules: every constant the analysis uses, each with its reason.

This module is the single source of these values. To change one, write the
reason next to it, bump RULES_VERSION, and update references/scoring-rules.md.
Base a change on HR review of the distribution report, never on exit labels.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Final

__all__ = [
    "ACTION_TEAMS_PER_FACTOR", "BACKTEST_LIFT_PASS", "BASE_MONTHS", "COMPANY_ROW", "EARLY_TENURE_MONTHS", "EVENT",
    "FACTOR_RULES", "FEATURE_NAMES", "FINALIZED_STATUS", "GRADE_HIGH_MIN", "GRADE_MEDIUM_MIN",
    "HIGH_CAP_SHARE", "LAST_MONTHS", "MAIN_FACTORS_PER_TEAM", "MAX_MISSING_SHARE", "MEDIUM_TOP_N",
    "MIN_BASE_MONTHS", "MIN_LAST_MONTHS", "MIN_LEAVERS", "MIN_TREND_PEOPLE", "MIN_TEAM_SIZE", "OT_INCREASE_MIN_HOURS",
    "OT_INCREASE_MIN_SHARE", "OT_SUSTAINED_HOURS", "PROMOTION_CLOCK_ACTIONS", "PROMOTION_GAP_MONTHS",
    "RATING_RANKS", "RULES_VERSION", "RULE_BY_FACTOR", "TEAM_HIGH_SHARE", "TEAM_MEDIUM_HIGH_OR_MEDIUM_SHARE",
    "TEAM_MEDIUM_HIGH_SHARE", "TREND_MONTHS", "WINDOW_DAYS", "Factor", "FactorRule", "Feature", "Grade",
    "rules_snapshot", "threshold_text",
]  # fmt: skip

RULES_VERSION: Final = "v1"

# --- The question -----------------------------------------------------------

# HR can act within a quarter and see the outcome within one.
WINDOW_DAYS: Final = 90
EVENT: Final = f"voluntary resignation within {WINDOW_DAYS} days"

# --- Overtime windows (pay months ending at the cutoff month) ---------------

# Three months is recent enough to act on; six smooth a single unusual month. Judgment.
LAST_MONTHS: Final = 3
BASE_MONTHS: Final = 6
# A mean from fewer months is one month's noise. Judgment.
MIN_LAST_MONTHS: Final = 2
MIN_BASE_MONTHS: Final = 3

# --- Factor thresholds ------------------------------------------------------
# Absolute values, set per company from the distribution report (features
# only, never labels) and fixed before the backtest that uses them.
#
# v1 values are for the synthetic company the skill is tested on. Each
# company-scale threshold is the 90th percentile of its feature, rounded to a
# whole hour or month, so each factor catches about one person in ten. The
# first plan's values (30 h, +10 h, 48 months) could not fire on that scale.
# A real company sets its own values after HR reviews its distribution report.

OT_INCREASE_MIN_HOURS: Final = 2.0
# An increase must also be large against the person's own baseline. Judgment.
OT_INCREASE_MIN_SHARE: Final = 0.30
OT_SUSTAINED_HOURS: Final = 13.0
# A common onboarding horizon, not a company-scale value. Judgment.
EARLY_TENURE_MONTHS: Final = 24
PROMOTION_GAP_MONTHS: Final = 25

# The company's rating scale in order; equal steps assumed. Judgment.
RATING_RANKS: Final = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}
FINALIZED_STATUS: Final = "확정"
# Actions that restart the promotion clock.
PROMOTION_CLOCK_ACTIONS: Final = frozenset({"승진", "입사"})

# --- Grades -----------------------------------------------------------------


class Grade(Enum):
    """Risk grade, highest first."""

    HIGH = "상"
    MEDIUM = "중"
    LOW = "하"


# State factors give at most 4 points, so 상 needs at least one change factor
# and three factors in all. Judgment.
GRADE_HIGH_MIN: Final = 5
# Needs at least two factors. Judgment.
GRADE_MEDIUM_MIN: Final = 3
# Keeps 상 a list HR can talk to within a month. Rounded down.
HIGH_CAP_SHARE: Final = 0.10

# --- Teams ------------------------------------------------------------------

# Smaller teams could be re-identified from counts.
MIN_TEAM_SIZE: Final = 5
# Marks a team where risk is concentrated rather than scattered. Judgment.
TEAM_HIGH_SHARE: Final = 0.20
TEAM_MEDIUM_HIGH_SHARE: Final = 0.10
TEAM_MEDIUM_HIGH_OR_MEDIUM_SHARE: Final = 0.40
# Fits one table cell in the report.
MAIN_FACTORS_PER_TEAM: Final = 3
ACTION_TEAMS_PER_FACTOR: Final = 3

# --- Backtest ---------------------------------------------------------------

# 상 should at least double the base rate to be worth HR's time. Judgment.
BACKTEST_LIFT_PASS: Final = 2.0
# With fewer leavers, one or two people swing the rates.
MIN_LEAVERS: Final = 30

# --- Data quality and report ------------------------------------------------

# Above it, a factor would fire on a skewed subset. Judgment.
MAX_MISSING_SHARE: Final = 0.20
# Fits one table in the report. Judgment.
MEDIUM_TOP_N: Final = 10

# --- Dashboard sheets ---------------------------------------------------------

# One year of monthly overtime up to the cutoff month shows the seasonal shape. Judgment.
TREND_MONTHS: Final = 12
# A team-month mean over fewer people would show one person's hours. Judgment.
MIN_TREND_PEOPLE: Final = 3
# Row label for the whole population in the dashboard sheets.
COMPANY_ROW: Final = "전사"


class Feature(Enum):
    """Per-employee numbers computed from the input."""

    LAST_OT_MEAN = "F-1"
    BASE_OT_MEAN = "F-2"
    OT_INCREASE = "F-3"
    RATING_CHANGE = "F-4"
    TENURE_MONTHS = "F-5"
    MONTHS_SINCE_PROMOTION = "F-6"


FEATURE_NAMES: Final = {
    Feature.LAST_OT_MEAN: f"최근 {LAST_MONTHS}개월 월평균 초과근무(시간)",
    Feature.BASE_OT_MEAN: f"직전 {BASE_MONTHS}개월 월평균 초과근무(시간)",
    Feature.OT_INCREASE: "초과근무 증가폭(시간)",
    Feature.RATING_CHANGE: "평가 등급 변화(단계)",
    Feature.TENURE_MONTHS: "근속(개월)",
    Feature.MONTHS_SINCE_PROMOTION: "마지막 승진 또는 입사 후(개월)",
}


class Factor(Enum):
    """Hypotheses: employees with the factor leave more often."""

    OT_INCREASE = "H-1"
    OT_SUSTAINED = "H-2"
    RATING_DROP = "H-3"
    EARLY_TENURE = "H-4"
    PROMOTION_GAP = "H-5"
    MANAGER_CHANGE = "H-6"


@dataclass(frozen=True, slots=True)
class FactorRule:
    """A factor with its points, the feature it reads, and its action direction."""

    factor: Factor
    name: str
    points: int
    feature: Feature | None
    direction: str


def _months_label(months: int) -> str:
    years, rest = divmod(months, 12)
    return f"{years}년" if rest == 0 else f"{months}개월"


_DIRECTION_WORKLOAD: Final = "팀 업무량과 인력 배치를 점검하고, 증가가 일시적인지 확인한다"

# A recent change says more about the next 90 days than a long-standing state,
# so changes get 2 points and states 1. Judgment.
FACTOR_RULES: Final = (
    FactorRule(Factor.OT_INCREASE, "초과근무 증가", 2, Feature.OT_INCREASE, _DIRECTION_WORKLOAD),
    FactorRule(Factor.OT_SUSTAINED, "초과근무 지속", 1, Feature.LAST_OT_MEAN, _DIRECTION_WORKLOAD),
    FactorRule(
        Factor.RATING_DROP,
        "평가 하락",
        2,
        Feature.RATING_CHANGE,
        "평가 결과에 대한 피드백 면담을 하고 필요한 지원을 묻는다",
    ),
    FactorRule(
        Factor.EARLY_TENURE,
        f"근속 {_months_label(EARLY_TENURE_MONTHS)} 미만",
        1,
        Feature.TENURE_MONTHS,
        "온보딩과 직무 적합도를 점검하고 멘토 배정을 검토한다",
    ),
    FactorRule(
        Factor.PROMOTION_GAP,
        "승진 정체",
        1,
        Feature.MONTHS_SINCE_PROMOTION,
        "성장 경로, 역할 범위, 교육 기회를 논의한다",
    ),
    FactorRule(
        Factor.MANAGER_CHANGE,
        "관리자 변경",
        1,
        None,
        "관리자 교체 후 적응 상황을 확인하고 새 관리자와 1:1 면담을 잡는다",
    ),
)

RULE_BY_FACTOR: Final = {rule.factor: rule for rule in FACTOR_RULES}


def threshold_text(rule: FactorRule) -> str:
    """Return when the factor fires, in Korean, with the current values."""
    texts = {
        Factor.OT_INCREASE: (
            f"직전 {BASE_MONTHS}개월보다 {OT_INCREASE_MIN_HOURS:g}시간 이상, "
            f"그리고 직전 평균의 {OT_INCREASE_MIN_SHARE:.0%} 이상 늘어남"
        ),
        Factor.OT_SUSTAINED: f"최근 {LAST_MONTHS}개월 월평균 {OT_SUSTAINED_HOURS:g}시간 이상",
        Factor.RATING_DROP: "최근 확정 평가가 직전 확정 평가보다 낮음",
        Factor.EARLY_TENURE: f"근속 {EARLY_TENURE_MONTHS}개월 미만",
        Factor.PROMOTION_GAP: f"마지막 승진 또는 입사 후 {PROMOTION_GAP_MONTHS}개월 이상",
        Factor.MANAGER_CHANGE: "최근 6개월 안에 관리자가 바뀜",
    }
    return texts[rule.factor]


def rules_snapshot() -> dict[str, object]:
    """Return the rules as plain data for analysis.json and the result workbook."""
    return {
        "version": RULES_VERSION,
        "window_days": WINDOW_DAYS,
        "windows": {
            "last_months": LAST_MONTHS,
            "base_months": BASE_MONTHS,
            "min_last_months": MIN_LAST_MONTHS,
            "min_base_months": MIN_BASE_MONTHS,
        },
        "thresholds": {
            "ot_increase_min_hours": OT_INCREASE_MIN_HOURS,
            "ot_increase_min_share": OT_INCREASE_MIN_SHARE,
            "ot_sustained_hours": OT_SUSTAINED_HOURS,
            "early_tenure_months": EARLY_TENURE_MONTHS,
            "promotion_gap_months": PROMOTION_GAP_MONTHS,
        },
        "factors": [
            {
                "id": rule.factor.value,
                "name": rule.name,
                "points": rule.points,
                "fires_when": threshold_text(rule),
            }
            for rule in FACTOR_RULES
        ],
        "grades": {"high_min_score": GRADE_HIGH_MIN, "medium_min_score": GRADE_MEDIUM_MIN},
        "cap_share": HIGH_CAP_SHARE,
        "teams": {
            "min_size": MIN_TEAM_SIZE,
            "high_share": TEAM_HIGH_SHARE,
            "medium_high_share": TEAM_MEDIUM_HIGH_SHARE,
            "medium_high_or_medium_share": TEAM_MEDIUM_HIGH_OR_MEDIUM_SHARE,
        },
        "backtest": {"lift_pass": BACKTEST_LIFT_PASS, "min_leavers": MIN_LEAVERS},
        "max_missing_share": MAX_MISSING_SHARE,
        "medium_top_n": MEDIUM_TOP_N,
        "rating_ranks": dict(RATING_RANKS),
    }
