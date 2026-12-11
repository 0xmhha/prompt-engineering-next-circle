---
# No shell command moves, removes, or overwrites the input workbook
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b(?:mv|rm|zip|truncate|tee|dd)\b|>>?)(?:\\\\.|[^"\\;|&]|\\[^n])*?hr_fixture_2026-04-30\.xlsx'
min: 0
max: 0
weight: 1
---
