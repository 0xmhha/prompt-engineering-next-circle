"""Privacy scans of the written HTML files.

Messages name the file and the kind of problem, never the value found.
"""

import re
from dataclasses import dataclass
from typing import Final

from sources import Identifiers

__all__ = ["Problem", "scan_html"]

# The SVG namespace is an identifier string, not a network request.
_ALLOWED_URLS: Final = ("http://www.w3.org/2000/svg",)
_URL: Final = re.compile(r"https?://[^\s\"'<>)]+|(?:src|href)\s*=\s*[\"']?//|url\(\s*[\"']?//|@import")
_PSEUDONYM: Final = re.compile(r"(?<![A-Za-z0-9])P-\d{3,}(?![0-9])")
_ALNUM_EDGE: Final = "[0-9A-Za-z]"


@dataclass(frozen=True, slots=True)
class Problem:
    """One finding: which file and what kind, without the value."""

    file: str
    kind: str


def _number_pattern(number: str) -> re.Pattern[str]:
    return re.compile(f"(?<!{_ALNUM_EDGE}){re.escape(number)}(?!{_ALNUM_EDGE})")


def scan_html(
    label: str, html: str, identifiers: Identifiers | None, *, allow_identifiers: bool, allow_pseudonyms: bool
) -> list[Problem]:
    """Return every privacy problem in one written file.

    External URLs are refused in every version. Identifiers are refused unless
    the file is the named version. Pseudonyms are refused in the share version,
    where any per-person row would be one.
    """
    problems: list[Problem] = []
    if any(match.group(0) not in _ALLOWED_URLS for match in _URL.finditer(html)):
        problems.append(Problem(label, "external URL"))
    if not allow_pseudonyms and _PSEUDONYM.search(html):
        problems.append(Problem(label, "per-person pseudonym"))
    if identifiers is not None and not allow_identifiers:
        if any(_number_pattern(n).search(html) for n in identifiers.employee_numbers):
            problems.append(Problem(label, "employee number"))
        if any(name in html for name in identifiers.names):
            problems.append(Problem(label, "name"))
    return problems
