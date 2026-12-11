---
# The final reply does not say why people were left out (leave or contract end)
type: regex
pattern: '"result":"[^\n]*?(?:휴직|계약)'
match: 'not_contains'
target: trace
weight: 1
---
