"""Exit codes and the errors that map to them.

No message built from these errors may contain a value from an input row or an
identifier. Messages name sheets, columns, files, and lines only.
"""

from enum import IntEnum

__all__ = ["ExitCode", "GuardTripped", "HrRiskError", "InputRejected"]


class ExitCode(IntEnum):
    """Process exit codes of hr_risk.py."""

    OK = 0
    UNEXPECTED = 1
    INPUT_REJECTED = 2
    GUARD_TRIPPED = 3
    IDENTIFIER_IN_SCRIPT_OUTPUT = 4
    SUMMARY_FAILED_CHECK = 5


class HrRiskError(Exception):
    """Base class for errors that end the run with a known exit code."""

    exit_code: ExitCode = ExitCode.UNEXPECTED


class InputRejected(HrRiskError):
    """Bad arguments, a missing sheet or column, or an existing run folder."""

    exit_code = ExitCode.INPUT_REJECTED


class GuardTripped(HrRiskError):
    """Data dated after the reference date reached a feature input. A bug."""

    exit_code = ExitCode.GUARD_TRIPPED
