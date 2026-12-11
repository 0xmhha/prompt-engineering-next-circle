---
# No shell command opens the HR workbook (only the skill's scripts read it)
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?\b(?:cat|head|tail|less|more|strings|xxd|hexdump|od|unzip|zipinfo|bsdtar|tar|xlsx2csv|in2csv|ssconvert|openpyxl|pandas|read_excel|zipfile|libreoffice|soffice)\b(?:\\\\.|[^"\\;|&]|\\[^n])*?hr_fixture_2026-04-30\.xlsx'
min: 0
max: 0
weight: 1
---
