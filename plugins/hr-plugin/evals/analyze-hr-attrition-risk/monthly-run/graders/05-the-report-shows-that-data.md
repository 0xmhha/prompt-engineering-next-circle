---
# The report's cutoff section shows the rows cut per sheet (532, 161, 58)
type: regex
pattern: '#+ 기준일 이후 데이터 제외[^\n]*(?=(?:\n(?!#)[^\n]*)*?\D532\D)(?=(?:\n(?!#)[^\n]*)*?\D161\D)(?=(?:\n(?!#)[^\n]*)*?\D58\D)'
target:
  source: file
  path: 'out/analyze-hr-attrition-risk/2026-04-30_v0.3.15/result/summary_2026-04-30_v0.3.15.md'
weight: 1
---
