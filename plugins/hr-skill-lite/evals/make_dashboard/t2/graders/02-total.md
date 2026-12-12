---
# The page shows 전체 인원 6
type: regex
pattern: '전체 인원(?:\s|<[^>]*>|:|·)*6(?!\d)'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
