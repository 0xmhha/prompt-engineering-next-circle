"""Exit codes and the errors that carry them."""

from enum import IntEnum

__all__ = ["DashboardError", "ExitCode", "InputRejected", "PrivacyCheckFailed"]


class ExitCode(IntEnum):
    """Process exit codes of make_dashboard.py."""

    OK = 0
    UNEXPECTED = 1
    INPUT_REJECTED = 2
    PRIVACY_CHECK_FAILED = 4


class DashboardError(Exception):
    """An expected failure with its exit code. Messages never hold an identifier."""

    exit_code = ExitCode.UNEXPECTED


class InputRejected(DashboardError):
    """A file is missing, unreadable, or does not match the expected layout."""

    exit_code = ExitCode.INPUT_REJECTED


class PrivacyCheckFailed(DashboardError):
    """A written file holds an identifier, a per-person row it must not, or an external URL."""

    exit_code = ExitCode.PRIVACY_CHECK_FAILED
