# 2. 멀티 에이전트 시스템 프롬프트

## 서브에이전트 정의 읽기
```
.claude/agents/hr-analyst.md 를 열어서 그대로 보여줘.
그리고 description, tools, model, 본문이 각각 누구에게 읽히고 무슨 역할을 하는지 한 줄씩 설명해줘. 파일은 고치지 마.
```

## 브리프 A안 (5회)
```
hr-analyst 서브에이전트에게 아래 "전달할 문장"만 그대로 전달해서 일을 시켜줘.
내 말을 보태거나, 규칙을 덧붙이거나, 문장을 고치지 마.

전달할 문장: 인사 데이터 엑셀에서 분석 대상 인원이 몇 명인지 알려줘.

이 작업을 5번 반복해줘.
- 매번 새 hr-analyst 서브에이전트를 써줘.
- hr-analyst 가 돌려준 답을 한 글자도 고치지 말고 week3/runs/brief_A_1/result.txt 부터 week3/runs/brief_A_5/result.txt 까지 저장해줘.
- 다 끝나면 만들어진 폴더 목록만 보여줘. 채점은 아직 하지 마.
```

## 브리프 B안 (5회)
```
hr-analyst 서브에이전트에게 아래 "브리프"를 그대로 전달해서 일을 시켜줘.
내 말을 보태거나 브리프를 고치지 마.

--- 브리프 시작 ---
목표: 원본 인사 데이터 엑셀을 점검해 아래 네 값을 구한다.
입력: 작업 폴더 바로 아래의 원본 인사 데이터 엑셀. '개요' 시트에 기준일이, 'v_employees_current' 시트에 기준일 현재 직원이, 'hr_personnel_actions' 시트에 인사 기록이 있다.
제약: 대상 인원은 재직자와 휴직자를 모두 포함한다. '퇴사라벨' 시트는 열지 않는다. 파일을 고치거나 새로 만들지 않는다.
완료 기준: total = 재직 인원 + 휴직 인원 이어야 한다. future_resign_rows 는 action_type 이 '퇴사'이고 날짜가 기준일보다 뒤인 행의 수다.
반환 형식: as_of=YYYY-MM-DD total=N on_leave=N future_resign_rows=N  (이 한 줄만)
--- 브리프 끝 ---

이 작업을 5번 반복해줘.
- 매번 새 hr-analyst 서브에이전트를 써줘.
- hr-analyst 가 돌려준 답을 한 글자도 고치지 말고 week3/runs/brief_B_1/result.txt 부터 week3/runs/brief_B_5/result.txt 까지 저장해줘.
- 다 끝나면 만들어진 폴더 목록만 보여줘. 채점은 아직 하지 마.
```

## 채점
```
python3 week3/grader/grade.py brief 를 실행해서 나온 결과를 그대로 보여줘.
```

## 라우팅: 누구에게 맡길까
```
week3/tasks/routing_requests.txt 에 요청 10개가 있어.
요청마다 hr-analyst, dashboard-builder, hr-reviewer 중 누구에게 맡길지를 각 서브에이전트의 description 만 보고 골라줘.

- 이번에는 고르기만 하고 실제로 맡기지는 마. (실제 분석은 시간이 오래 걸려.)
- 고른 결과를 week3/runs/routing.csv 에 저장해줘. 첫 줄은 request_no,actual 이고 그 아래 한 줄에 요청 하나씩이야. (예: 1,hr-analyst)
- 서브에이전트 파일의 본문과 week3/grader, week3/solutions 폴더는 보지 마. description 줄만 근거로 삼아줘.
```

```
python3 week3/grader/grade.py routing 을 실행해서 나온 결과를 그대로 보여줘.
```

## description 고치기
```
.claude/agents 의 세 파일에서 description 줄만 아래처럼 바꿔줘. 본문과 다른 줄은 그대로 둬.

hr-analyst: 원본 인사 데이터 엑셀로 퇴직 위험 점수와 등급을 계산해 결과 엑셀을 만든다. "분석해줘", "등급을 매겨줘", "점수를 다시 계산" 요청에 사용. 화면을 만들거나 결과를 검산하는 일에는 쓰지 않는다.
dashboard-builder: (직접 써 보세요: 무엇을 하는지 + 언제 쓰는지 + 언제 쓰지 않는지)
hr-reviewer: (직접 써 보세요: 무엇을 하는지 + 언제 쓰는지 + 언제 쓰지 않는지)
```

## 역할 경계 더하기
```
week3/solutions/agent_role_lines.md 를 읽고, 거기 적힌 "역할 경계" 줄들을 .claude/agents/hr-analyst.md 와 .claude/agents/dashboard-builder.md 본문 끝에 각각 붙여줘.
description 과 tools 줄은 건드리지 마. 끝나면 두 파일의 본문을 보여줘.
```
