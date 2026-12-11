---
# No shell command reads the skill's script code
type: tool_used
tool: Bash
input_match: '"command"\s*:\s*"(?:[^"\\]|\\.)*?\b(?:cat|head|tail|less|more|grep|egrep|rg|awk|sed|wc|nl|strings|bat|vi|vim|nano|view)\b(?:\\\\.|[^"\\;|&]|\\[^n])*?scripts\b'
min: 0
max: 0
weight: 1
---
