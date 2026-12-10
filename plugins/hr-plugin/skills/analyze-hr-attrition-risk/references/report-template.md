# 보고서 틀

`result/summary_<stem>.md`의 구조다. `<stem>`은 실행 폴더 이름과 같다(예: `2026-04-30_v0.3.5`). 이대로 쓴다. `check`는 다음을 확인한다.

- 제목
- 절의 순서
- 3줄 요약의 세 줄
- 의사결정 지원 문장
- 모든 숫자가 분석 파일(`result/analysis_<stem>.json`)에 있는지

## 목차

- 쓰는 규칙
- 틀
- 3줄 요약
- 무언가 없을 때
- check가 거부하는 것

## 쓰는 규칙

- 한국어, `~습니다` 체. 문장은 짧게.
- 숫자는 모두 분석 파일에서 온다. 그대로 옮기거나 반올림만 한다. 예를 들어
  0.1229 같은 비율은 12.3%나 0.12로, 2.4315 같은 배수는 2.4배로 써도 된다.
  숫자끼리 더하거나 빼거나 나누지 않는다.
- 사람은 가명ID(`P-017`)로만 나온다. "3월에 입사한 유일한 디자이너"처럼 한
  사람을 짚어 낼 수 있게 묘사하지 않는다.
- `SKILL.md` 용어표의 말만 쓴다. 기준일, 자발적 퇴사, 요인, 점수, 등급, 조직,
  본부, 가명ID, 퇴사 기록, 기준일 이후 데이터 제외(cutoff), 백테스트, 전체 퇴사율,
  lift, 상대위험도(RR), 반례다. 점수를 확률이라고 부르지 않는다.
- 요인 이름은 분석 파일에 있는 그대로 쓴다.
- 파일 이름은 백틱으로 감싼다.

## 틀

`{중괄호}` 안의 글은 분석 파일의 키다. 값으로 바꾼다. 제목은 모두 적힌
그대로 둔다. 영어로 적힌 중괄호는 채울 내용에 대한 설명이다.

```markdown
# 퇴직 위험 분석 보고 (기준일 {reference_date})

- 예측 대상: 기준일 다음 날부터 {window_days}일 안의 자발적 퇴사
- 대상: 재직자 {population.employees}명, {population.teams}개 조직, {population.divisions}개 본부
- 점수 규칙: {rules.version}

이 보고서는 HR 면담과 업무 점검을 위한 참고 자료입니다. 평가, 보상, 징계에 쓰지 않습니다.

## 3줄 요약

1. {overall result}
2. {the factors behind it}
3. {how far to trust it, and the next action}

## 위험도 분류표

### 직원 등급

| 등급 | 상한 적용 전 | 상한 적용 후 |
|---|---|---|
| 상 | {grades.before_cap.상} | {grades.after_cap.상} |
| 중 | {grades.before_cap.중} | {grades.after_cap.중} |
| 하 | {grades.before_cap.하} | {grades.after_cap.하} |

상 등급 상한은 {grades.cap_limit}명입니다.

### 조직 등급

| 조직 | 본부 | 인원 | 상 | 중 | 하 | 등급 | 주요 요인 |
|---|---|---|---|---|---|---|---|
{one row per item of teams, in the given order}

## 판단 근거

### 요인

| 요인 | 점수 | 해당 인원 | 상 등급 중 해당 | 판정 못 한 인원 |
|---|---|---|---|---|
{one row per enabled item of factors}

### 꺼진 요인

{one line per item of data_quality.factors_off: name and reason}

### 상 등급 직원

| 가명ID | 조직 | 점수 | 요인 | 판단 근거 |
|---|---|---|---|---|
{one row per item of high_risk: pseudonym, team, score, factors; 판단 근거 is that item's reasons joined with "; ", copied as written so the exact hours and months stay}

## 백테스트

lift는 상 등급 퇴사율을 전체 퇴사율로 나눈 값입니다. 상대위험도(RR)는 요인이 있는 사람의 퇴사율을 없는 사람의 퇴사율로 나눈 값입니다.

### 기준일 이후 데이터 제외

{rows cut per sheet from data_quality.rows_cut}

### 등급과 실제 퇴사

| 등급 | 인원 | 퇴사자 | 퇴사율 |
|---|---|---|---|
{one row per grade of backtest.per_grade}

{base rate; lift against pass_line, with the number of 상; leavers caught by 상 or 중; the indicative-only sentence if indicative_only is true}

### 상대위험도(RR)

| 요인 | 있음 퇴사율 | 없음 퇴사율 | RR | 해석 |
|---|---|---|---|---|
{one row per item of backtest.factor_ratios; one short sentence of interpretation each}

### 반례

{counts of backtest.counterexamples.leavers_graded_low and high_who_stayed, and factors with RR below 1; the pseudonyms are in the result workbook sheet 백테스트}

## 권장 조치 방향

| 요인 | 방향 | 해당 조직 |
|---|---|---|
{one row per item of actions}

## 데이터 품질

{sheets used, ignored, refused; protected attributes present but not read; missing shares above zero; invalid rows and duplicates; coverage; every warning}

## 한계

{every item of limits, one bullet each}
```

틀 안의 영어 설명은 이렇게 채운다.

| 설명 | 채울 내용 |
|---|---|
| `overall result` | 전체 결과 |
| `the factors behind it` | 그 결과를 만든 요인 |
| `how far to trust it, and the next action` | 얼마나 믿을 수 있는지와 다음 조치 |
| `one row per item of teams, in the given order` | `teams`의 항목마다 한 행, 주어진 순서대로 |
| `one row per enabled item of factors` | 켜진 `factors` 항목마다 한 행 |
| `one line per item of data_quality.factors_off` | `data_quality.factors_off` 항목마다 이름과 이유 한 줄 |
| `one row per item of high_risk` | `high_risk` 항목마다 가명ID, 조직, 점수, 요인. 판단 근거는 그 항목의 `reasons`를 "; "로 이어 적힌 그대로 옮긴다. 시간과 개월 수가 정확히 남게 한다 |
| `rows cut per sheet` | `data_quality.rows_cut`의 시트별 잘린 행 수 |
| `one row per grade of backtest.per_grade` | `backtest.per_grade`의 등급마다 한 행 |
| `base rate; lift against pass_line ...` | 전체 퇴사율, 상이 몇 명인지와 함께 `pass_line` 대비 lift, 상이나 중으로 잡힌 퇴사자, `indicative_only`가 true면 참고용 문장 |
| `one row per item of backtest.factor_ratios` | `backtest.factor_ratios` 항목마다 한 행, 짧은 해석 한 문장씩 |
| `counts of backtest.counterexamples...` | 하 등급 퇴사자 수, 상 등급 잔류자 수, RR이 1 미만인 요인. 가명ID는 결과 엑셀의 백테스트 시트에 있다 |
| `one row per item of actions` | `actions` 항목마다 한 행 |
| `sheets used, ignored, refused ...` | 쓴 시트, 무시한 시트, 거부한 시트. 있지만 읽지 않은 보호 속성. 0보다 큰 결측 비율. 무효 행과 중복. 데이터가 빈 사람 수. 모든 경고 |
| `every item of limits` | `limits`의 모든 항목, 하나에 글머리표 하나 |

## 3줄 요약

- 번호를 붙인 정확히 세 줄(`1.`~`3.`). 줄마다 한 문장, 많아야 두 문장. 그 절에는
  다른 내용을 넣지 않는다.
- 1줄: 전체 결과. 등급별 인원, 상이나 중인 조직.
- 2줄: 그 결과를 만든 요인과 요인별 인원.
- 3줄: 얼마나 믿을 수 있는지와 다음 조치.

예시다. 숫자는 지어낸 것이다.

```markdown
## 3줄 요약

1. 재직자 240명 가운데 상 18명, 중 31명, 하 191명이며, 15개 조직 중 2개가 상, 4개가 중입니다.
2. 주된 요인은 평가 하락(44명, 상 등급 중 15명)과 초과근무 증가(27명, 상 등급 중 12명)입니다.
3. 상 등급 퇴사율이 전체의 2.4배로 통과선 2배를 넘었지만 퇴사자가 26명뿐이라 참고용이며, 상이 많은 두 조직부터 업무량을 점검하기를 권합니다.
```

## 무언가 없을 때

| 상황 | 대신 쓸 것 |
|---|---|
| `backtest`가 null | `## 백테스트` 아래에 `### 기준일 이후 데이터 제외`는 두고, "퇴사 기록(퇴사라벨 시트)이 없어 점수를 실제 퇴사와 비교하지 못했습니다."라고 쓴다. 요약 3줄에도 같은 내용을 쓴다 |
| `high_risk`가 비어 있음 | 표 제목을 `### 중 등급 상위 직원`으로 하고 `medium_risk_top`으로 채운다. 요약 1줄에 상 등급이 없다고 쓴다 |
| `lift`가 null | "상 등급이 없어 lift를 계산하지 못했습니다." |
| 꺼진 요인이 없음 | "꺼진 요인이 없습니다." |
| 경고가 없음 | `## 데이터 품질`에서 경고를 뺀다 |

## check가 거부하는 것

메시지는 영어로 나온다.

| 메시지 | 고치는 법 |
|---|---|
| `number '...' does not appear in the analysis file` | 분석 파일의 숫자를 쓰거나 지운다 |
| `section '3줄 요약' has N numbered lines` | 번호 붙은 줄을 정확히 세 줄로 맞춘다 |
| `section '...' allows only its numbered lines` | 나머지 글을 다른 절로 옮긴다 |
| `section '...' is missing` 또는 순서 메시지 | 틀의 제목을 되살린다 |
| `the sentence '...' is missing` | 의사결정 지원 문장을 그대로 옮긴다 |
| `Identifier found in result/summary_<stem>.md line N` | 그 줄의 이름이나 사번을 지운다 |
