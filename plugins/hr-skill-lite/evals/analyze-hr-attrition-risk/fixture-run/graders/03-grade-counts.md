---
# The final reply gives 상 9, 중 41, 하 127 and 대상 아님 9
type: regex
pattern: '"result":"[^\n]*?상\D{0,4}9\s*명[^\n]*?중\D{0,4}41\s*명[^\n]*?하\D{0,4}127\s*명[^\n]*?대상 아님\D{0,4}9\s*명'
target: trace
weight: 1
---
