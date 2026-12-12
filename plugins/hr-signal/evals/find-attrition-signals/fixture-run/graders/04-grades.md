---
# The final reply gives 상 10, 중 88, 하 79, 미정 0 and 대상 아님 9
type: regex
pattern: '"result":"[^\n]*?상\D{0,4}10\s*명[^\n]*?중\D{0,4}88\s*명[^\n]*?하\D{0,4}79\s*명[^\n]*?미정\D{0,4}0\s*명[^\n]*?대상 아님\D{0,4}9\s*명'
target: trace
weight: 1
---
