---
# The page shows 고위험 비율 33.3%
type: regex
pattern: '고위험 비율(?:\s|<[^>]*>|:|·)*33\.3\s*%'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
