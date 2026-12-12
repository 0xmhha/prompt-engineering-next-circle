# 보고서 양식 (`report.md`)

`verify.py`가 `calc.csv` 차이 0을 보고한 뒤에 쓴다. 숫자는 모두 `summary.json`에서 그대로 옮긴다.
새로 더하거나 나누지 않는다. `verify.py --report`가 `summary.json`에 없는 숫자를 찾아낸다.

- 가명(`P-001`)은 보고서에 쓰지 않는다. 사람 단위 내용은 `calc.csv`에 있다고만 쓴다.
- 등급은 순서다. "확률", "퇴사할 사람"이라고 쓰지 않는다. "신호가 겹친 사람"이라고 쓴다.
- 퇴사 기록이 있으면 퇴사자 쪽에서 먼저 말한다: "자발적 퇴사자 44명 중 33명이 상·중".
- 아래 `{키}`는 `summary.json`의 키다. 백분율은 `_pct` 값을 그대로 쓴다.

```markdown
# 퇴사 신호 점검 ({reference_date} 기준)

## 1. 데이터
- 기준일 {reference_date}. 전체 {people}명 중 대상 {in_scope}명, 대상 아님 {not_in_scope}명. 대상 아님의 사유는 쓰지 않는다.
- 기준일 뒤 행은 표마다 잘라 냈다: {rows_cut_after_reference_date}를 표 이름과 함께.
- 매핑하지 못한 필드: {unmapped}. 없으면 "없음".
- grades_possible이 false면: "점수 필드 <필드>를 찾지 못해 이번 달은 등급을 매기지 않았다." 2·4·5·6절은 "등급 없음"으로 쓰고 3절만 쓴다.

## 2. 등급
- 상 {grades.상} / 중 {grades.중} / 하 {grades.하} / 미정 {grades.미정}.
- 상 상한 {high_cap}명. 상한 전 상 {high_before_cap}명.
- 팀별 표: 팀 | 대상 인원(in_scope) | 상 | 중 | 하 | 미정 | 보상 점검 대상 | 근태 확인 ({teams}).

## 3. 지표
- 표: 지표 | 걸린 인원 / 판정 인원 | 비율(share_pct) | 기준값의 분포 위치(threshold_percentile, 있는 지표만) ({indicators}).
- 지표 이름: rating_drop 평가 하락, promotion_held 승진 보류, stagnation 승진 정체, pay_position 보상 위치, overtime_increase 초과근무 증가.
- indicator_warnings가 있으면 줄마다 "지난 실행 대비 5%p 이상 움직임"으로. previous_run이 없으면 "비교할 지난 실행 없음".
- 입사 12개월 미만 {early_tenure}명: 지표로 쓰지 않는 관찰이다. 이 사람들도 다른 사람과 같은 규칙으로 등급을 받는다.

## 4. 검증
- check가 null이면: "퇴사 기록이 없어 실제 퇴사와 비교하지 않았다." 4·5절은 이 한 줄로 끝낸다.
- 자발적 퇴사자 {check.voluntary_leavers}명 중 {check.recall}명이 상·중({check.recall_pct}%).
- 검증 대상 {check.evaluated}명(다른 사유 퇴사 {check.left_other_reason}명 제외), 퇴사율 {check.leave_rate_pct}%.
- 상 퇴사율 {check.high_leave_rate_pct}%, 배수(lift) {check.lift}.
- 등급별 표: 등급 | 인원(people_by_grade) | 퇴사자(leavers_by_grade).

## 5. 반례
- 하인데 퇴사한 사람 {check.missed_leavers}명, 상인데 남은 사람 {check.high_stayers}명. 가명은 calc.csv에 있다.

## 6. 상한과 라벨
- 위험 규칙으로 상·중이 된 사람 {check.flagged_risk}명 = 검증 대상의 {check.flagged_risk_pct}%. over_cap이 true면 "50%를 넘었다. 등급은 그대로 둔다."
- 보상 점검 대상만으로 하에서 중이 된 사람 {lifted_by_talent}명(별도 줄).
- 라벨: 보상 점검 대상 {labels.보상 점검 대상}명, 근태 확인 {labels.근태 확인}명, 둘 다 {labels.both}명. 근태 확인은 등급을 바꾸지 않는다.

## 7. 한계
- 기준값은 합성 회사 하나에서 정했다. 다른 회사·다른 달에서 같은 성능을 보장하지 않는다.
- 등급은 사람 사이의 순서이고 확률이 아니다.
- 퇴사 의향, 구직 활동처럼 가장 강한 예측 요인은 인사 데이터에 없다.
```
