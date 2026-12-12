---
# The final reply gives 9 leavers of 16 graded 상, 15 leavers graded 하 and 7 stayers graded 상
type: regex
pattern: '"result":"(?=[^\n]*?상 등급 퇴사\D{0,4}9\s*/\s*16)(?=[^\n]*?하 등급 퇴사자\D{0,4}15\s*명)[^\n]*?상 등급 잔류자\D{0,4}7\s*명'
target: trace
weight: 1
---
