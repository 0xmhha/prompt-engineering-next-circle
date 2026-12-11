---
# The share dashboard has no external http/https URL other than the SVG namespace
type: regex
pattern: 'https?://(?!www\.w3\.org/2000/svg)'
match: 'not_contains'
target:
  source: file
  path: '2026-04-30/result/dashboard_share_2026-04-30_v0.3.15.html'
weight: 1
---
