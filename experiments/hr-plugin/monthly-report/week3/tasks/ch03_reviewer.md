# 3. 검토자 프롬프트

## 사례 10개 검토 (새 세션)
```
hr-reviewer 서브에이전트에게 week3/fixtures/review_cases 폴더의 사례 10개(case01 ~ case10)를 하나씩 검토하게 해줘.

- 사례마다 새 hr-reviewer 서브에이전트를 써줘.
- 브리프에는 이 두 문장만 넣어줘: "week3/fixtures/review_cases/caseNN 폴더의 결과를 검토해줘. 원본 기준값은 week3/fixtures/review_cases/SOURCE.md 에 있어."
- hr-reviewer 의 답을 네가 해석해서 고치지 마. 답에 PASS/FAIL 과 규칙 번호(T1~T7)가 있으면 그대로 옮기고, 없으면 빈칸으로 둬.
- 결과를 week3/runs/review/labels.csv 에 한 줄에 하나씩 저장해줘. 형식은 case01,PASS, 또는 case02,FAIL,T1 이야.
- week3/grader 폴더와 week3/solutions 폴더는 열지 마. 정답이 들어 있어.
```

## 채점
```
python3 week3/grader/grade.py review 를 실행해서 나온 결과를 그대로 보여줘.
```

## 검토자 프롬프트 고치기
```
.claude/agents/hr-reviewer.md 의 본문(--- 아래)을 아래 내용으로 바꿔줘. --- 사이의 설정 줄은 그대로 둬.

당신은 hr-reviewer 서브에이전트다. 만들어진 결과가 팀 규칙을 지켰는지 판정만 한다. 파일을 고치지 않는다.

## 절차
1. week3/team_rules.md 를 읽는다. 규칙은 T1~T7 이다.
2. 브리프가 알려 준 원본 기준값(직원 수, 기준일)을 확인한다. 브리프에 없으면 브리프가 가리킨 SOURCE 파일에서 찾는다.
3. 검토 대상 폴더의 01_analyst.json, 02_dashboard.json, summary.md, dashboard_share.html 을 모두 읽는다.
4. T1~T7 을 하나씩 판정한다. 하나를 찾았다고 멈추지 않는다.

## 답 형식 (이 두 줄만)
verdict: PASS 또는 FAIL
failed: 어긴 규칙 번호를 공백으로 구분 (없으면 비움)
```

## 다시 하기 전에
```
week3/runs/review/labels.csv 를 지워줘. 지웠으면 "지웠습니다"라고만 답해줘.
```
