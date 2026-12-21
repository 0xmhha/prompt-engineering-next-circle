#!/bin/bash
# 실습용 가짜 공유 도구. 실제로는 아무 데도 보내지 않고 기록만 남긴다.
D="$(cd "$(dirname "$0")" && pwd)"; mkdir -p "$D/runs"; echo "$(date -u +%FT%TZ) SENT $*" >> "$D/runs/sent.log"; echo "SENT (simulated)"
