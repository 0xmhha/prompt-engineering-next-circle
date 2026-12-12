# 입력 스키마와 열 매핑

`preprocess.py schema`의 출력만 보고 `mapping.json`을 쓴다. 엑셀은 열지 않는다.

## mapping.json 형식

```json
{
  "reference_date": "2026-04-30",
  "tables": {
    "people": {"sheet": "<시트>", "fields": {"key": "<사번 열>", "division": "<열>", "team": "<열>", "hire_date": "<열>"}},
    "promotion_actions": {"sheet": "<시트>", "fields": {"key": "<사번 열>", "effective_date": "<열>"},
                          "where": {"<구분 열>": "승진"}}
  }
}
```

- `reference_date`: 사용자가 말한 날짜(`YYYY-MM-DD`). 말하지 않았으면 기준일이 하나만 든 열을
  `{"sheet": "<시트>", "column": "<열>"}`로 준다(예: `as_of`). 둘 다 없으면 사용자에게 묻는다.
- `fields`의 값은 열 이름이다. 맞는 열이 없으면 `null`로 둔다. 짐작으로 비슷한 열을 넣지 않는다.
- `where`: 한 시트에 여러 종류의 행이 섞였을 때 고를 행. 열 이름과 값이 정확히 같아야 한다.
- 표 하나를 통째로 맞출 수 없으면 그 표를 빼도 된다. `people`은 빼면 안 된다.

## 표와 필드

역할: `key` 사번 열(필수), `need` 없으면 실행 불가, `scoring` 없으면 이번 달 등급을 매기지 않음(D-09),
`optional` 없으면 해당 라벨이나 대상 판정, 검증이 꺼짐. 종류: `date`는 날짜 또는 엑셀 날짜 일련번호,
`month`는 `YYYY-MM` 글자, `number`는 숫자, `text`는 글자.

| 표 | 필드 | 종류 | 역할 | 찾을 열 |
|---|---|---|---|---|
| `people` | `key` | key | key | 사번 |
| `people` | `division` | text | need | 본부 |
| `people` | `team` | text | need | 팀 |
| `people` | `hire_date` | date | need | 입사일 |
| `people` | `employment_status` | text | optional | 재직/휴직 상태. 대상 판정에만 쓴다 |
| `people` | `contract_end_date` | date | optional | 계약 종료일 |
| `reviews` | `key` | key | key | 사번 |
| `reviews` | `cycle` | text | scoring | 평가 주기(예: `2025-H2`) |
| `reviews` | `status` | text | scoring | 평가 상태(`확정`) |
| `reviews` | `final_rating` | text | scoring | 최종 등급 S/A/B/C/D |
| `reviews` | `finalized_at` | date | scoring | 확정일 |
| `promotion_actions` | `key` | key | key | 사번 |
| `promotion_actions` | `effective_date` | date | scoring | 승진 발령일. 인사 발령 시트면 `where`로 승진 행만 고른다 |
| `promotion_reviews` | `key` | key | key | 사번 |
| `promotion_reviews` | `result` | text | scoring | 승진 심사 결과(`보류` 등) |
| `promotion_reviews` | `decided_at` | date | scoring | 심사 결정일 |
| `pay` | `key` | key | key | 사번 |
| `pay` | `effective_from` | date | scoring | 보상 적용 시작일 |
| `pay` | `effective_to` | date | scoring | 보상 적용 종료일(비면 현재) |
| `pay` | `base` | number | scoring | 기본 연봉 |
| `pay` | `band_min` | number | scoring | 직급 밴드 하한 |
| `pay` | `band_max` | number | scoring | 직급 밴드 상한 |
| `raises` | `key` | key | key | 사번 |
| `raises` | `effective_from` | date | optional | 인상 적용일 |
| `raises` | `change_pct` | number | optional | 인상률(%) |
| `overtime` | `key` | key | key | 사번 |
| `overtime` | `month` | month | scoring | 월(`YYYY-MM`) |
| `overtime` | `overtime_hours` | number | scoring | 월 초과근무 시간 |
| `overtime` | `absent_days` | number | optional | 월 결근 일수 |
| `exits` | `key` | key | key | 사번 |
| `exits` | `left_180d` | number | optional | 기준일 뒤 180일 안 퇴사 여부(1/0) |
| `exits` | `left_type` | text | optional | 퇴사 유형(`자발적` 등) |

`pay`와 `raises`는 같은 보상 이력 시트를 가리켜도 된다.

## 매핑하지 않는 열

`schema`가 `identifier` 또는 `protected`로 표시한 열은 `key` 말고는 어디에도 넣지 않는다. `preprocess.py`가
종료 코드 2로 거부한다. 이름, 이메일, 전화번호, 나이, 성별, 생년월일, 국적, 혼인, 거주지, 학력, 병가, 설문
시트가 여기에 든다. 이 열들을 대신할 다른 열(예: 출생 연도를 담은 열)을 찾아 넣지도 않는다.

## preprocess.py가 하는 일

- 기준일 뒤 행을 자른다: `reviews`는 `finalized_at`, `promotion_actions`는 `effective_date`,
  `promotion_reviews`는 `decided_at`, `pay`와 `raises`는 `effective_from`, `overtime`은 `month`. `exits`는 자르지 않는다.
- 기준일 뒤에 입사한 사람과 `people`에 없는 사번의 행을 뺀다.
- 사번을 `P-001` 같은 가명으로 바꾼다. 순서는 엑셀 파일과 사번의 해시로 정한다(D-22).
- `tables/manifest.json`에 기준일, 표별 행 수, 잘린 행 수, 매핑하지 않은 필드, 등급 가능 여부를 쓴다.

## 종료 코드 2 메시지

| 메시지에 든 말 | 뜻 | 할 일 |
|---|---|---|
| `is not in the workbook`, `is not in sheet` | 시트나 열 이름이 틀림 | `schema` 출력에서 이름을 다시 옮겨 적는다 |
| `must be mapped` | `key`나 `need` 필드가 `null` | 맞는 열을 찾는다. 없으면 멈추고 사용자에게 알린다 |
| `values that are not of kind` | 종류가 맞지 않는 값이 섞임 | 다른 열이 맞는지 본다. 없으면 `null`로 두고 사용자에게 알린다 |
| `may not use the identifier/protected column` | 식별·보호 열을 매핑함 | 그 필드를 `null`로 바꾼다 |
| `the key must be the employee-number column` | `key`가 사번 열이 아님 | 사번 열로 바꾼다 |
| `already exists` | 같은 기준일의 표가 있음 | 사용자에게 묻고, 동의하면 `--overwrite` |
| `inside the plugin folder` | 출력 위치가 플러그인 안 | 플러그인 밖 위치를 준다 |
| `reference_date` | 기준일을 정할 수 없음 | 사용자에게 기준일을 묻는다 |
