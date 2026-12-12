---
# The share dashboard has no pseudonym such as P-001
type: regex
pattern: '\bP-\d+\b'
match: 'not_contains'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
