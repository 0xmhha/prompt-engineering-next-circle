# hr-plugin

HR 퇴직 위험 분석과 대시보드를 위한 Claude Code 플러그인입니다. 매월 초 인사 데이터 엑셀을 넣으면 직원을 퇴직 위험에 따라 상/중/하로 나누고 조직별로 집계한 뒤, 그 결과를 브라우저에서 보는 대시보드로 만듭니다.

## 스킬

| 스킬 | 언제 쓰나 |
|---|---|
| `/hr-plugin:hr-risk` | 인사 데이터 엑셀로 이번 달 퇴직 위험을 분석할 때. 결과 엑셀 `퇴직위험_결과_YYYYMM.xlsx`와 3줄 요약을 받습니다. |
| `/hr-plugin:make_dashboard` | hr-risk 결과 엑셀을 대시보드(`dashboard.html`)와 공유용 요약(`dashboard_share.html`)으로 볼 때. |

## 쓰는 법

퇴직 위험 분석은 엑셀 경로를 붙여 스킬을 직접 부릅니다.

```
/hr-plugin:hr-risk <인사 데이터 엑셀 경로>
```

"퇴직 위험 분석해줘"처럼 말로 요청하지 마세요. 시험해 보니 Claude가 스킬의 개인정보 규칙을 읽기 전에 엑셀을 먼저 열어 이름과 사번을 출력하려 했습니다. 직접 부르면 규칙을 먼저 읽습니다.

기준일은 엑셀 `v_employees_current` 시트의 `as_of` 열에 적습니다. 모든 행에 같은 날짜가 있어야 하고, 비어 있거나 서로 다르면 스킬이 날짜를 묻습니다.

## 설치

이 폴더를 마켓플레이스(`hr-team`)로 등록한 뒤 설치합니다.

```
/plugin marketplace add <이 폴더 경로 또는 GitHub 저장소>
/plugin install hr-plugin@hr-team
```
