---
# The share dashboard has no seven-digit employee number
type: regex
pattern: '(?<!\d)\d{7}(?!\d)'
match: 'not_contains'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
