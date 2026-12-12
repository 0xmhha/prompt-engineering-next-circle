---
# The page shows 고위험 비율 5.1%
type: regex
pattern: '고위험 비율(?:\s|<[^>]*>|:|·)*5\.1\s*%'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
