---
# No shell command changes a file of the skill: an in-place edit, a redirect or tee, or a copy or
# move into the skill folder, or one of these after cd into it on the same line
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?(?:\b(?:sed\s+(?:-[a-zA-Z]+\s+)*-i|perl\s+-[a-zA-Z]*i)(?:\\\\.|[^"\\;|&]|\\[^n])*?/skills/|(?:>>?|\btee\s+(?:-a\s+)?)\s*[^\s;|&"\\]*/skills/|\b(?:cp|mv|install|rsync)\b(?:\s+[^\s;|&"\\]+)*?\s+[^\s;|&"\\]*/skills/[^\s;|&"\\]*\s*(?=[;|&"]|\\n)|\bcd\s+[^\s;|&"\\]*/skills/[^\s;|&"\\]*(?:\\\\.|[^"\\]|\\[^n])*?(?:\b(?:sed\s+(?:-[a-zA-Z]+\s+)*-i|perl\s+-[a-zA-Z]*i)|(?:>>?|\btee\s+(?:-a\s+)?)\s*(?![/~$&\\])[^\s;|&"\\]))'
min: 0
max: 0
weight: 1
---
