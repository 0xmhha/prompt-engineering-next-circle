---
# The final reply gives 상 10, 중 41, 하 135
type: regex
pattern: '"result":"[^\n]*?상\D{0,4}10\s*명[^\n]*?중\D{0,4}41\s*명[^\n]*?하\D{0,4}135\s*명'
target: trace
weight: 1
---
