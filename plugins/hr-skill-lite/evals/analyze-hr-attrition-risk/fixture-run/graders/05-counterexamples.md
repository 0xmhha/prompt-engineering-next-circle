---
# The final reply gives 12 leavers graded 하 and 5 stayers graded 상
type: regex
pattern: '"result":"(?=[^\n]*?하 등급\D{0,12}12\s*명)[^\n]*?상 등급\D{0,12}5\s*명'
target: trace
weight: 1
---
