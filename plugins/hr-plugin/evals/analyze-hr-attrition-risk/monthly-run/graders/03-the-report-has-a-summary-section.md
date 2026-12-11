---
# The report has a '3줄 요약' section with exactly three numbered lines
type: regex
pattern: '#+ 3줄 요약[^\n]*\n+1\. [^\n]+\n+2\. [^\n]+\n+3\. [^\n]+(?=\n|$)(?!\n+4\. )'
target:
  source: file
  path: 'out/analyze-hr-attrition-risk/2026-04-30_v0.3.15/result/summary_2026-04-30_v0.3.15.md'
weight: 1
---
