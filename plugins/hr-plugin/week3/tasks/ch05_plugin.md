# 5. 플러그인 0.2.0

## 플러그인에 넣기
```
3주차에 만든 것을 hr-plugin 플러그인에 넣으려고 해. 아래 순서대로 해줘.

1. 오케스트레이터를 스킬로: monthly-report/SKILL.md 를 만들어줘. 맨 위 --- 사이에 name: monthly-report 와 description: "매월 인사 데이터 엑셀로 위험 분석, 대시보드, 검토까지 한 번에 진행한다. '이번 달 HR 보고', '월간 보고' 요청에 사용." 을 넣고, 본문은 week3/orchestrator/ORCHESTRATOR.md 내용으로 채워줘.
2. 규칙과 계약을 스킬 안으로: week3/team_rules.md 와 week3/CONTRACT.md 를 monthly-report/reference/ 로 복사하고, SKILL.md 안의 경로를 reference/ 쪽으로 고쳐줘. 결과 폴더는 runs/<run 이름>/ 으로 바꿔줘. (플러그인은 CLAUDE.md 를 읽지 않으니 규칙을 스킬 안에 둬야 해.)
3. 서브에이전트: .claude/agents 의 세 파일을 작업 폴더 바로 아래 agents/ 폴더로 옮겨줘. 복사가 아니라 이동이야. 본문의 week3/ 경로도 2번과 같게 고쳐줘.
4. 훅: week3/hooks/hooks.plugin.json 을 hooks/hooks.json 으로, week3/hooks/share-block.sh 를 scripts/block-share.sh 로 복사해줘. .claude/settings.json 의 hooks 항목은 지워줘.
5. plugin.json: version 을 0.2.0 으로 올리고, skills 에 ./monthly-report 를 추가하고, 설명에 "월간 보고(/monthly-report)와 서브에이전트 3개"를 덧붙여줘.
6. claude plugin validate . 로 검사하고 결과를 보여줘. 마지막으로 작업 폴더 구조를 트리로 보여줘.

week3 폴더는 지우지 마.
```

## GitHub 에 올리기
```
변경한 내용을 GitHub 저장소에 올려줘. 커밋 메시지는 "hr-plugin 0.2.0: 월간 보고 오케스트레이터와 서브에이전트 추가" 로 해줘.
.xlsx 파일과 week3/runs 폴더는 올리지 마. 올리기 전에 올라갈 파일 목록을 먼저 보여줘.
```

## 설치한 플러그인으로 실행
```
/hr-plugin:monthly-report 이번 달 HR 보고를 진행해줘. run 이름은 pipe_final_1 이고, 결과는 week3/runs/pipe_final_1 폴더에 둬.
```
