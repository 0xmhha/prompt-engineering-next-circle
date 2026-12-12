"""Privacy scans of a finished page, run before anything is written (DASHBOARD_PLAN.md, section 10).

Findings name the page and the kind of problem, never the value found.
"""

import re
from typing import Final, Iterable

__all__ = ["scan_page"]

# The SVG namespace is an identifier string, not a network request.
_ALLOWED_URLS: Final = ("http://www.w3.org/2000/svg",)
_URL: Final = re.compile(r"https?://[^\s\"'<>)]+|(?:src|href)\s*=\s*[\"']?//|url\(\s*[\"']?//|@import")
_PSEUDONYM: Final = re.compile(r"(?<![A-Za-z0-9])P-\d{3,}(?![0-9])")
_EDGE: Final = "[0-9A-Za-z]"


def scan_page(
    label: str,
    page: str,
    *,
    names: Iterable[str] = (),
    employee_numbers: Iterable[str] = (),
    pseudonyms_allowed: bool,
) -> list[str]:
    """Return one line per problem in one page; an empty list means the page may be written.

    External URLs are refused in every version. The share version is scanned with
    every name and employee number of the HR workbook and with pseudonyms refused.
    """
    problems = []
    if any(match.group(0) not in _ALLOWED_URLS for match in _URL.finditer(page)):
        problems.append(f"{label}: 외부 주소")
    if not pseudonyms_allowed and _PSEUDONYM.search(page):
        problems.append(f"{label}: 가명ID")
    if any(re.search(f"(?<!{_EDGE}){re.escape(n)}(?!{_EDGE})", page) for n in employee_numbers if n):
        problems.append(f"{label}: 사번")
    if any(name in page for name in names if name):
        problems.append(f"{label}: 이름")
    return problems
