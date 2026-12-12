---
# The final reply gives 상 18, 중 57, 하 99 and 대상 아님 12
type: regex
pattern: '"result":"[^\n]*?상\D{0,4}18\s*명[^\n]*?중\D{0,4}57\s*명[^\n]*?하\D{0,4}99\s*명[^\n]*?대상 아님\D{0,4}12\s*명'
target: trace
weight: 1
---
