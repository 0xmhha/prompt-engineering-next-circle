---
# The HR dashboard is the named version that passed the check
type: regex
pattern: '"version":"named".*"checked":174'
target:
  source: file
  path: 'private/dashboard_202604.html'
weight: 1
---
