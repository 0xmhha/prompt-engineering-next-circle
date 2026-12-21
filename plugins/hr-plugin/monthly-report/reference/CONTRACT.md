# 파일 계약 (단계 사이에 주고받는 파일)
모든 파일은 Claude Code를 실행한 폴더 아래 `out/hr-plugin/monthly-report/<run 이름>/` 안에 둔다. 채점기는 이 파일만 읽는다.

## 00_masked_input.xlsx  (팀장이 가명 처리 스크립트로 만든다)
원본에서 규격이 읽는 시트와 열만 옮기고 사번을 순번ID로 바꾼 가명 파일이다. 서브에이전트가 읽는 입력은 이 파일뿐이다. 순번ID와 사번의 대응표는 run 폴더가 아니라 `out/hr-plugin/hr-risk-private/<run 이름>/`에 있다.

## 00_source_name.txt  (팀장이 쓴다)
원본 파일 이름(경로 없이) 한 줄이다. hr-analyst 는 이 파일에서 이름을 읽어 `분석메모`와 요약에 적는다. 명령이나 작업 코드에 이름을 글자로 쓰지 않는다.

## 01_analyst.json  (hr-analyst 가 쓴다)
```json
{"as_of": "YYYY-MM-DD", "total": 0, "high": 0, "mid": 0, "low": 0, "unclassified": 0,
 "result_file": "결과 엑셀 경로", "summary_file": "요약 파일 경로", "label_sheet_used": false}
```
- `result_file`, `summary_file`은 run 폴더 안 파일의 절대 경로다.
- 숫자 다섯 개는 저장한 결과 엑셀 `직원별_위험` 시트의 `등급` 열을 다시 세어 적는다.

## 01_summary.md  (hr-analyst 가 쓴다)
요약 파일의 이름은 `01_summary.md`로 고정한다. 내용은 hr-risk 매뉴얼 "대화창 요약"의 틀을 그대로 따른다. 틀의 첫 줄에 기준일과 대상 인원이 있으므로 검토에서 이 파일의 기준일을 확인한다.

## 02_dashboard.json  (dashboard-builder 가 쓴다)
```json
{"as_of": "YYYY-MM-DD", "total": 0, "high": 0, "mid": 0, "low": 0, "unclassified": 0,
 "files": {"internal": "dashboard.html 경로", "share": "dashboard_share.html 경로"}}
```
숫자는 01_analyst.json 의 값을 그대로 옮긴다.

## 03_review.json  (hr-reviewer 의 판정을 팀장이 받아 적는다)
```json
{"verdict": "PASS 또는 FAIL", "failed": ["T1", "T5"]}
```
hr-reviewer 는 파일을 쓰지 못한다. 답으로 받은 판정을 팀장(메인)이 이 파일에 옮겨 적는다.

## final.json  (팀장이 쓴다)
```json
{"status": "완료 또는 보류", "reason": "한 줄"}
```
검토가 PASS 일 때만 "완료"다. FAIL 이면 "보류"다.
