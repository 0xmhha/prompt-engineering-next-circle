---
# The final reply gives 42 leavers of 162 (25.9%) and 27 of 42 graded 상 or 중 (64.3%)
type: regex
pattern: '"result":"(?=[^\n]*?42\s*/\s*162\s*명?\s*\(?[^\n]{0,12}?25\.9\s*%)[^\n]*?27\s*/\s*42\s*명?\s*\(?64\.3\s*%'
target: trace
weight: 1
---
