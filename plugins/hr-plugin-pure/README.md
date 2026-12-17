# hr-plugin

HR 퇴직 위험 분석과 대시보드를 위한 Claude Code 플러그인입니다. 매월 초 인사 데이터 엑셀을 넣으면 퇴직 위험이 높은 직원과 조직을 상/중/하로 나누고, 그 결과를 브라우저에서 보는 대시보드로 만듭니다.

## 스킬

| 스킬 | 언제 쓰나 |
|---|---|
| `/hr-plugin:hr-risk` | 인사 데이터 엑셀로 이번 달 퇴직 위험을 분석할 때. 결과 엑셀 `퇴직위험_결과_YYYYMM.xlsx`와 3줄 요약을 받습니다. |
| `/hr-plugin:make_dashboard` | hr-risk 결과 엑셀을 대시보드(`dashboard.html`)와 공유용 요약(`dashboard_share.html`)으로 볼 때. |

## 설치

이 폴더를 마켓플레이스(`hr-team`)로 등록한 뒤 설치합니다.

```
/plugin marketplace add <이 폴더 경로 또는 GitHub 저장소>
/plugin install hr-plugin@hr-team
```
