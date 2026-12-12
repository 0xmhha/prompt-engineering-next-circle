# 지표 설정 문서

`calc.csv`를 이 문서대로 계산한다. `scripts/verify.py`가 같은 규칙으로 다시 계산해 칸마다 비교한다.
기준일은 `tables/manifest.json`의 `reference_date`다. 날짜는 `YYYY-MM-DD`, 월은 `YYYY-MM`이다.

## 계산 원칙

- 표에 있는 값만 쓴다. 기준일 뒤 행은 전처리에서 이미 빠졌다.
- 소수 비교는 정확한 십진 계산으로 한다(Python `fractions.Fraction(문자열)` 또는 `decimal`). float로
  평균을 내면 2.0이 1.9999999999999991이 되어 기준값에 딱 걸린 사람의 판정이 바뀐다.
- "개월"은 꽉 찬 개월 수다: (끝 연도 − 시작 연도) × 12 + (끝 월 − 시작 월), 끝 날짜의 일이 시작 날짜의 일보다
  작으면 1을 뺀다.

## 대상

`people.csv`의 사람마다 `scope`를 정한다.

- `대상 아님`: `employment_status`가 `휴직`이거나, `contract_end_date`가 기준일 뒤이고 기준일부터 90일 이내.
  이 사람의 나머지 칸은 모두 비운다.
- 그 밖은 `대상`.

## 차원 (`1` 걸림, `0` 안 걸림, `NA` 해당 없음, `LOST` 손실)

| 차원 | 규칙 | `NA` | `LOST` |
|---|---|---|---|
| `rating` | `reviews.csv`에서 `status`=`확정`이고 `finalized_at`이 있고 `final_rating`이 S/A/B/C/D인 행을 `cycle` 순으로 놓고, 끝에서 두 번째 − 마지막 ≥ 1등급(S=5, A=4, B=3, C=2, D=1)이면 `1` | 그런 행이 2개 미만 | 그런 행이 2개 미만인데, 입사일 이후에 시작한 확정 평가 주기(표 전체의 `cycle`, 시작일: H1=1월 1일, H2=7월 1일)가 2개 이상 |
| `growth` | 기준일 전 12개월 안(꽉 찬 개월 수 < 12)에 결정된 `promotion_reviews.csv`의 `result`=`보류`가 있거나, 마지막 승진(`promotion_actions.csv`, 없으면 입사일)부터 기준일까지 25개월 이상이면 `1` | 없음 | 없음 |
| `pay` | 기준일에 유효한 `pay.csv` 행(`effective_from` ≤ 기준일, `effective_to`가 비었거나 ≥ 기준일) 중 `effective_from`이 가장 늦은 행에서 base ÷ ((band_min + band_max) ÷ 2) < 0.95이면 `1` | 없음 | 유효한 행이 없음 |
| `workload` | `overtime.csv`의 `overtime_hours`로, 최근 3개월(기준월 포함) 평균 − 그 전 6개월 평균 ≥ 2.0시간이고, 그 증가가 앞 평균의 30% 이상(앞 평균이 0이면 이 조건은 통과)이면 `1` | 두 구간 중 하나에 값이 없음 | 앞 6개월 구간의 첫날 이전에 입사했는데, 최근 3개월 값이 2개 미만이거나 앞 6개월 값이 3개 미만 |

`LOST` 판정이 `NA`보다 먼저다. `judged`는 `0` 또는 `1`인 차원 수, `fired`는 `1`인 차원 수다.

## 등급

| `risk_grade` | 조건 |
|---|---|
| `미정` | `LOST`인 차원이 있거나 `judged`가 0 |
| `상` | `fired` ÷ `judged` ≥ 0.75 |
| `중` | `fired` ≥ 1 |
| `하` | `fired` = 0 |

상한: `상`은 `대상`인 사람 수의 10%(소수점 버림)까지다. 넘으면 `fired ÷ judged`가 높은 순, 같으면 `fired`가
많은 순, 같으면 `pid` 순으로 남기고 나머지는 `중`이 된다.

`grade`는 `risk_grade`와 같다. 단, `risk_grade`가 `하`이고 라벨에 `보상 점검 대상`이 있으면 `중`이다.

## 라벨 (`대상`인 사람만, 여럿이면 아래 순서대로 `;`로 잇는다)

| 라벨 | 조건 |
|---|---|
| `보상 점검 대상` | `rating` 규칙의 조건(`확정`, `finalized_at` 있음, S/A/B/C/D)을 만족하는 평가 중 `cycle` 순으로 마지막 행이 A 또는 S이고(그런 행이 1개뿐이어도 그 행을 본다), `raises.csv`에서 `change_pct`가 비어 있지 않은 가장 최근 행(`effective_from` 순)의 값 < 3 |
| `근태 확인` | `overtime.csv`의 `absent_days` 합이 기준월과 그 전 5개월 동안 1일 이상 |

## `calc.csv` 형식

열 순서: `pid,team,scope,rating,growth,pay,workload,judged,fired,risk_grade,grade,labels`.
`people.csv`의 모든 사람을 `pid` 순으로 한 줄씩 쓴다. UTF-8, 쉼표 구분, 따옴표는 필요한 칸에만, 줄 끝은 `\n`
(Python이면 `csv.writer(f, lineterminator="\n")`; 기본값 `\r\n`은 `verify.py`가 차이로 보고한다).

## 설정값

`verify.py`의 `SETTINGS`와 같아야 한다(테스트가 확인한다).

| 설정 | 값 |
|---|---|
| `rating_drop_grades` | 1 |
| `held_window_months` | 12 |
| `stagnation_months` | 25 |
| `pay_ratio_below` | 0.95 |
| `overtime_recent_months` | 3 |
| `overtime_earlier_months` | 6 |
| `overtime_increase_hours` | 2.0 |
| `overtime_increase_pct` | 30 |
| `high_share_of_judged` | 0.75 |
| `high_cap_pct` | 10 |
| `scope_contract_days` | 90 |
| `talent_ratings` | A,S |
| `talent_raise_below_pct` | 3 |
| `absence_window_months` | 6 |
| `absence_days` | 1 |
| `flag_cap_pct` | 50 |
| `warn_change_pp` | 5 |
| `early_tenure_months` | 12 |
