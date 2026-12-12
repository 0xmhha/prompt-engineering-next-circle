---
# The share dashboard has no external URL other than the SVG namespace
type: regex
pattern: 'https?://(?!www\.w3\.org/2000/svg)'
match: 'not_contains'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
