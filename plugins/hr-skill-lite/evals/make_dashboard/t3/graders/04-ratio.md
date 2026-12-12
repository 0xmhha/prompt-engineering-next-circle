---
# The page shows 고위험 비율 0.0%
type: regex
pattern: '고위험 비율(?:\s|<[^>]*>|:|·)*0\.0\s*%'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
