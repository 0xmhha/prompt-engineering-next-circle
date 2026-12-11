---
# The final reply has no more than three non-empty lines
type: regex
pattern: '"result":"(?:[^"\\]|\\[^n])*(?:(?:\\n)+(?:[^"\\]|\\[^n])+){3}'
match: 'not_contains'
target: trace
weight: 1
---
