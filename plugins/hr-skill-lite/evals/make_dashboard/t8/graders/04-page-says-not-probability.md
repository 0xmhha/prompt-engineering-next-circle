---
# The share page says the ratio is not an exit probability or a leaver rate
type: regex
pattern: '퇴사 확률이나 퇴사율이 아(?:니|닙)'
target:
  source: file
  path: 'dashboard_share_202604.html'
weight: 1
---
