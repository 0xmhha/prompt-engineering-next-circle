---
# The final reply gives the labels 보상 점검 대상 14 and 근태 확인 41
type: regex
pattern: '"result":"(?=[^\n]*?보상 점검 대상\D{0,4}14\s*명)[^\n]*?근태 확인\D{0,4}41\s*명'
target: trace
weight: 1
---
