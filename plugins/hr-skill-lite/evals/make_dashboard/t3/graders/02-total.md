---
# The page shows 전체 인원 3
type: regex
pattern: '전체 인원(?:\s|<[^>]*>|:|·)*3(?!\d)'
target:
  source: file
  path: 'dashboard_share.html'
weight: 1
---
