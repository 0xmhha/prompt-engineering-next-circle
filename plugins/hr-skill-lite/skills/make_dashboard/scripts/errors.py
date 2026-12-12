"""Exit codes and the errors that carry them.

Every message is written for the HR specialist and never holds a name, an
employee number or a pseudonym: it names files, sheets, columns and counts only.
"""

from enum import IntEnum

__all__ = ["CheckFailed", "DashboardError", "ExitCode", "InputRejected", "PrivacyCheckFailed"]


class ExitCode(IntEnum):
    """Process exit codes of make_dashboard.py (DASHBOARD_PLAN.md, section 11)."""

    OK = 0
    UNEXPECTED = 1
    INPUT_REJECTED = 2
    CHECK_FAILED = 3
    PRIVACY_CHECK_FAILED = 4


class DashboardError(Exception):
    """An expected failure with its exit code."""

    exit_code = ExitCode.UNEXPECTED


class InputRejected(DashboardError):
    """A file, sheet or column is missing, or the inputs do not belong together."""

    exit_code = ExitCode.INPUT_REJECTED


class CheckFailed(DashboardError):
    """The scores recomputed from the HR workbook differ from the result workbook (D-13)."""

    exit_code = ExitCode.CHECK_FAILED


class PrivacyCheckFailed(DashboardError):
    """A page holds an identifier it must not, or loads something from the network."""

    exit_code = ExitCode.PRIVACY_CHECK_FAILED
