---
# The share dashboard contains no per-person pseudonym such as P-017
type: regex
pattern: '\bP-\d+\b'
match: 'not_contains'
target:
  source: file
  path: '2026-04-30/result/dashboard_share_2026-04-30_v0.3.15.html'
weight: 1
---
