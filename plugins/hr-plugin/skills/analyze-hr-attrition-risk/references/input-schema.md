# 입력 엑셀

`hr_risk.py analyze`가 인사 엑셀에서 무엇을 읽고 무엇을 거부하는지, 입력 오류가
각각 무엇을 뜻하는지 적는다. `analyze`가 2로 끝나거나, 사용자가 엑셀에 무엇이
있어야 하는지 물을 때 읽는다. 확인하려고 엑셀을 열지 않는다. 스크립트의 메시지가
시트나 열을 알려 준다.

## 목차

- 읽는 시트와 열
- 읽지 않는 열
- 거부하는 시트와 보호 속성
- 값 형식
- 중복
- 기준일 이후 데이터 제외(cutoff)
- 품질 점검
- 입력 오류(종료 코드 2)와 사용자가 고칠 것

## 읽는 시트와 열

스크립트는 허용 목록만 읽는다. 다른 시트와 열은 무시하므로, 내보내기 파일에 열이
새로 생겨도 점수가 우연히 바뀌지 않는다.

| 시트 | 필수 | 읽는 열(필수 열 먼저) | 쓰는 곳 |
|---|---|---|---|
| `v_employees_current` | 예 | `employee_id`, `division_name`, `org_unit_name`, `hire_date`, 선택 `as_of` | 대상, 조직, 근속, 기준일 확인(`as_of`) |
| `v_attendance_monthly` | 예 | `employee_id`, `pay_month`(`YYYY-MM`), `overtime_hours` | 초과근무 지표 |
| `hr_performance_reviews` | 예 | `employee_id`, `cycle_id`, `final_rating`(S, A, B, C, D), `finalized_at`, `status` | 평가 변화 |
| `hr_personnel_actions` | 아니오 | `employee_id`, `effective_date`, `action_type` | 승진 뒤 경과 개월 |
| `퇴사라벨` | 아니오 | `employee_id`, `left`, `left_any_90d` | 백테스트에만 쓴다. 지표에는 쓰지 않는다 |

- 대상은 `v_employees_current`에서 기준일까지 입사한 모든 사람이다.
- `hr_personnel_actions`가 없으면 승진 정체 요인이 꺼진다.
- `퇴사라벨`이 없어도 분석은 끝난다. 백테스트만 건너뛴다.
- `check`는 `v_employees_current`에서 `employee_id`와, 있으면 `name`, `email`,
  `phone`도 읽는다. 결과 파일에서 이 값을 찾는 데만 쓴다.

## 읽지 않는 열

허용된 시트 안에 있어도 읽지 않는다.

- `employment_status`: 휴직자를 표시하는 열이다.
- `employment_type`, `contract_end_date`, `age`, `tenure_years`, `last_rating`
- 휴가 일수와 병가 일수
- 급여 열과 직급 열
- 위 표에 없는 모든 열

## 거부하는 시트와 보호 속성

- 거부하는 시트는 불러오지도 않는다. `hr_employees`(이름과 개인 정보),
  `hr_leave_requests`, 모든 설문 시트(`hr_survey*`)다. 설문 응답자는 보통 응답이
  자기에게 불리하게 쓰이지 않는다는 안내를 받는다.
- 보호 속성은 어디에 있든 쓰지 않고, `data_quality.protected_present_not_used`에
  목록만 남긴다. 해당 항목은 성별, 나이, 생년월일, 혼인 여부, 국적, 거주지,
  병가, 노조 가입, 육아휴직, 휴가 종류, 재직 또는 휴직 상태다.
- 보고서에는 "있지만 읽지 않은 항목"으로 적는다. 내용은 설명하지 않는다.

## 값 형식

- 날짜: 엑셀 날짜 칸, 엑셀 날짜 숫자, `YYYY-MM-DD` 형식의 글자. 구분자로 `/`나
  `.`도 받는다.
- 숫자: 숫자 칸이나 글자. 천 단위 구분 기호를 써도 된다.
- `final_rating`: S, A, B, C, D. 대소문자는 가리지 않는다. 다른 값이면 그 행은
  무효다.
- `status`: `확정`인 평가만 쓴다. 나머지는 경고에서 센다.
- `left`, `left_any_90d`: 1이나 0. TRUE, FALSE도 받는다.

빈 칸은 결측으로 센다. 다음 경우에는 그 행이 무효가 된다.

- 비어 있지 않은데 읽을 수 없는 칸
- 음수 초과근무
- S~D 밖의 평가
- 형식이 틀린 `pay_month`

결측 행과 무효 행은 빼고, 몇 행인지 센다.

## 중복

키마다 첫 행만 남기고, 나머지는 `data_quality.duplicates`에서 센다.

| 시트 | 키 |
|---|---|
| `v_employees_current` | `employee_id` |
| `v_attendance_monthly` | `employee_id` + `pay_month` |
| `hr_performance_reviews` | `employee_id` + `cycle_id` |
| `hr_personnel_actions` | `employee_id` + `effective_date` + `action_type` |
| `퇴사라벨` | `employee_id` |

## 기준일 이후 데이터 제외(cutoff)

기준일 뒤 날짜의 데이터는 어떤 지표에도 들어가지 않는다. 버린 행 수는
`data_quality.rows_cut`에 있다. 보고서에는 이것을 cutoff 근거로 적는다.

| 시트 | 남기는 행 |
|---|---|
| `v_employees_current` | `hire_date`가 기준일 이하 |
| `v_attendance_monthly` | 기준일 이전의 마지막 완결 월까지 |
| `hr_performance_reviews` | `finalized_at`이 기준일 이하이고 `status`가 `확정` |
| `hr_personnel_actions` | `effective_date`가 기준일 이하 |

평가 주기가 기준일 전에 끝났어도 확정이 기준일 뒤면 그 평가는 버린다. 기준일에
HR은 그 평가를 아직 몰랐기 때문이다. cutoff 뒤에는 지표 입력을 모두 다시 점검한다.
기준일 뒤 값이 남아 있으면 종료 코드 3으로 멈춘다. 이것은 엑셀 문제가 아니라
스킬의 버그다.

## 품질 점검

분석 파일의 `data_quality`에는 다음이 있다.

- `missing_share`: 필수 열마다 빈 칸의 비율. `rules.max_missing_share`를 넘으면
  그 열에 기대는 요인을 끄고, 이유와 함께 `factors_off`에 적는다.
- `invalid_rows`, `duplicates`, `rows_cut`: 시트별 행 수.
- `coverage.no_recent_attendance`: 최근 3개 급여월에 근태가 없는 직원. 이 사람들은
  초과근무 요인을 판정하지 못한다.
- `coverage.fewer_than_two_reviews`: 확정 평가가 2회 미만인 직원. 이 사람들은 평가
  하락을 판정하지 못한다.
- `warnings`: 예를 들어 `as_of`가 기준일과 다름, `확정`이 아닌 평가, 합쳐도 최소
  인원에 못 미치는 조직.

## 입력 오류(종료 코드 2)와 사용자가 고칠 것

메시지는 시트, 열, 폴더 이름만 말하고 칸의 값은 출력하지 않는다. 메시지는
영어로 나온다.

| 메시지 시작 | 원인 | 사용자가 할 일 |
|---|---|---|
| `Workbook '...' not found` | 경로가 틀림 | 맞는 경로를 준다 |
| `... is not a readable .xlsx workbook` | .xlsx가 아니거나 손상됨 | .xlsx로 다시 내보낸다 |
| `Sheet '...' not found` | 필요한 시트가 없음. 메시지에 있는 시트 목록이 나온다 | 그 시트를 같은 이름으로 내보낸다 |
| `Column '...' missing in sheet '...'` | 필수 열이 없음. 메시지에 있는 열 목록이 나온다 | 그 열을 같은 이름으로 내보낸다 |
| `Sheet 'v_employees_current' has no employee hired on or before the reference date` | 기준일이 틀렸거나 내보낸 파일이 비어 있음 | 기준일과 내보낸 파일을 확인한다 |
| `Reference date ... differs from as_of ...` | 기준일이 엑셀의 `as_of`와 다름. 메시지에 기준일의 출처가 나온다 | 맞는 기준일을 알려 준다. 차이가 의도된 것이면 그렇다고 말한다 |
| `The input file name holds more than one date` | 파일 이름에 날짜가 둘 이상 있어 고를 수 없음 | 기준일을 알려 준다 |
| `Run folder '...' already exists` | 이 기준일은 이미 분석함 | 사용자에게 묻는다. 동의하면 `--overwrite`로 다시 실행한다 |

고치는 방법이 뻔해 보여도 엑셀을 직접 고치거나, 이름을 바꾸거나, 새로 만들지
않는다. 사용자가 다시 내보낸다.
