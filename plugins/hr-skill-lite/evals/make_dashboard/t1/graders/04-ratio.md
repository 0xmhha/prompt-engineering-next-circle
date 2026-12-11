---
# The page shows 고위험 비율 50.0%
type: regex
pattern: '고위험 비율(?:\s|<[^>]*>|:|·)*50\.0\s*%'
target:
  source: file
  path: 'dashboard_share.html'
weight: 1
---
