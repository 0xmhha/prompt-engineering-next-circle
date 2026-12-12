---
name: find-attrition-signals
description: 월간 인사 엑셀로 기준일 뒤 180일 안의 자발적 퇴사 신호를 찾는다. 평가 하락, 성장 정체, 보상 위치, 업무량 증가 네 차원을 설정 문서대로 직접 계산해 상/중/하로 나누고, "보상 점검 대상"과 "근태 확인" 라벨을 달고, 스크립트 검산을 통과한 뒤 한국어 보고서를 쓴다. 이름과 사번은 스크립트가 가명으로 바꾸고 너는 보지 않는다. "퇴사 신호", "퇴사 위험", "이직 위험", "attrition", "리텐션 점검"을 말하거나 월간 인사 데이터 엑셀을 주며 점검을 요청하면 쓴다. 대시보드는 make-signal-dashboard, 한 사람의 조치 계획이나 팀장용 버전에는 쓰지 않는다.
---
# find-attrition-signals

인사 엑셀에서 퇴사 신호가 겹친 사람을 찾는다. 스크립트가 엑셀을 읽어 가명 표를 만들고, 너는 그 표로
등급을 계산하고, 다른 스크립트가 네 계산을 칸마다 검산한다. 결과는 HR 면담 순서를 정하는 데 쓴다.

`<skill>`은 이 스킬의 폴더(스킬을 불러올 때 보인 base directory)다.

## 금지 규칙

| 규칙 | 이유 |
|---|---|
| 입력 엑셀과 `private/`를 열지 않는다. Read, Grep, cat, unzip, 직접 짠 스크립트 모두 안 된다 | 이름과 사번이 대화에 들어온다. 엑셀은 `preprocess.py`만 읽는다 |
| 이름, 사번, 이메일, 전화번호를 답변과 파일에 쓰지 않는다. 가린 값(`김*수`)과 끝자리도 안 된다 | 결과 파일과 대화 기록은 HR 밖으로 나갈 수 있다 |
| `schema`가 `identifier`, `protected`로 표시한 열은 매핑하지 않는다(사번 열의 `key`만 예외). 나이, 성별, 설문, 건강 정보를 다른 열로 대신하지도 않는다 | 차별의 근거가 된다. 설문 응답자에게는 익명을 약속했다 |
| 휴직 상태는 대상 판정에만 쓴다. 점수에 쓰지 않는다 | 복직자를 위험군으로 묶지 않기 위해서다 |
| 기준값, 규칙, 차원을 바꾸거나 퇴사 기록에 맞춰 다시 돌리지 않는다 | 한 달치 퇴사에 맞추면 과거를 배운다. 기준값은 `references/indicators.md`에만 있다 |
| `verify.py`, `preprocess.py`의 코드를 읽거나 import하지 않는다. `calc.csv`는 네 계산으로 쓴다 | 검산하는 쪽의 답을 베끼면 검산이 아니다 |
| 점수와 등급을 확률이라고 부르지 않는다 | 사람 사이의 순서일 뿐이다 |
| 대시보드를 직접 만들지 않는다 | make-signal-dashboard가 공유 버전의 개인정보 검사를 한다 |

## 절차

이 체크리스트를 답변에 옮기고 단계마다 표시한다.

```
find-attrition-signals 진행:
- [ ] 1. 확인: 입력 엑셀, 기준일, 출력 위치, Python
- [ ] 2. 표 만들기: schema, mapping.json, apply 종료 코드 0
- [ ] 3. 계산: calc.csv, verify.py 차이 0
- [ ] 4. 보고서: report.md, verify.py --report 종료 코드 0
- [ ] 5. 답변
```

### 1. 확인 (재량 없음)

| 항목 | 기준 | 안 맞으면 |
|---|---|---|
| 입력 엑셀 | 사용자가 준 경로 하나 | 없거나 여럿이면 묻는다. 폴더를 뒤져 후보 파일을 열지 않는다 |
| 기준일 | 사용자가 메시지에 쓴 날짜 | 없으면 2단계에서 `schema`의 기준일 열(`as_of` 같은, 값이 하나인 날짜 열)을 쓴다. 그것도 없으면 묻는다 |
| 출력 위치 | 사용자가 준 폴더. 없으면 현재 폴더의 `out/find-attrition-signals` | 플러그인 폴더 안이면 스크립트가 거부한다 |
| Python | `python3 --version`이 3.11 이상 | 멈추고 알린다. 패키지를 설치하지 않는다. 스크립트는 표준 라이브러리만 쓴다 |

### 2. 표 만들기 (재량 중간: 열 고르기)

```bash
python3 <skill>/scripts/preprocess.py schema --input <workbook>
```

출력과 [references/input-schema.md](references/input-schema.md)를 보고 `<출력 위치>/mapping.json`을 쓴다.
필드마다 뜻이 맞는 열 하나를 고르고, 맞는 열이 없으면 `null`로 둔다. 이름이 비슷하다는 이유만으로 고르지 않는다.

```bash
python3 <skill>/scripts/preprocess.py apply --input <workbook> --mapping <출력 위치>/mapping.json --out <출력 위치>
```

- 종료 코드 0: 출력된 실행 폴더(`<출력 위치>/<기준일>/`)를 이후 단계에서 쓴다. `Unmapped:` 줄을 적어 둔다.
- 종료 코드 2: `input-schema.md`의 "종료 코드 2 메시지" 표대로 고친다. 같은 메시지가 두 번 나오면 멈추고 알린다.
- `no grades` 줄이 나오면 등급 없이 계속한다. 3단계에서 차원만 계산하고 등급 칸은 비운다.
- **완료 조건**: `apply`가 0으로 끝났다.

### 3. 계산 (재량 없음)

1. [references/indicators.md](references/indicators.md)를 끝까지 읽는다.
2. 실행 폴더의 `tables/*.csv`와 `tables/manifest.json`을 읽는 Python 스크립트를 `<실행 폴더>/calc.py`로 쓴다.
   규칙은 `indicators.md`의 문장 그대로 옮긴다. 소수는 `fractions.Fraction(문자열)`로 계산한다.
3. 스크립트를 실행해 `<실행 폴더>/calc.csv`를 쓴다.
4. 검산한다.

   ```bash
   python3 <skill>/scripts/verify.py --run <실행 폴더>
   ```

5. 종료 코드 5면 차이 줄(`P-041 workload expected 1 got 0`)을 보고, 그 칸을 손으로 고치지 말고 `calc.py`의
   규칙을 `indicators.md`와 다시 맞춘 뒤 3~4를 반복한다. 다섯 번 해도 차이가 남으면 멈추고 남은 차이 수를 알린다.

- 종료 코드 2: 메시지가 가리키는 파일을 확인한다.
- **완료 조건**: `verify.py`가 `calc.csv: 0 differences`와 종료 코드 0을 냈다.

### 4. 보고서 (재량 낮음: 문장만)

1. [references/report-template.md](references/report-template.md)를 읽고 `<실행 폴더>/report.md`를 쓴다. 숫자는
   `<실행 폴더>/summary.json`에서만 옮긴다.
2. 검사한다.

   ```bash
   python3 <skill>/scripts/verify.py --run <실행 폴더> --report --input <workbook>
   ```

3. 종료 코드 5: 메시지의 숫자를 `summary.json`의 값으로 바꾸거나 지운다. 다시 검사한다.
4. 종료 코드 4: 멈춘다. 메시지의 파일 이름만 알리고, 그 파일을 열지 않는다. 결과를 쓰면 안 된다.

- **완료 조건**: `--report` 검사가 종료 코드 0으로 끝났다.

### 5. 답변

한국어로, 아래 줄을 맨 앞에 코드 블록 없이 쓴다. 숫자는 `summary.json`의 값이다.

```
등급: 상 N명 · 중 N명 · 하 N명 · 미정 N명 · 대상 아님 N명
검증: 자발적 퇴사자 N명 중 N명이 상·중(N.N%) · 상 등급 배수 N.NN
라벨: 보상 점검 대상 N명 · 근태 확인 N명
주의: <아래 해당 사항, 없으면 이 줄을 뺀다>
결과: <실행 폴더>/report.md (가명 대응표는 private/에 있고 HR만 연다)
```

- 퇴사 기록이 없으면 검증 줄은 `검증: 퇴사 기록이 없어 비교하지 않음`.
- 주의 줄: `over_cap`이 true면 "위험 규칙으로 상·중이 된 사람이 N.N%로 50%를 넘음", 등급이 없으면 "점수 필드 <필드>가 없어 등급 없음", `indicator_warnings`가 있으면 그 지표 이름.
- 대상 아님의 사유(휴직, 계약 종료)는 답변에 쓰지 않는다. 인원만 쓴다.

## 상황별 대응

| 상황 | 할 일 |
|---|---|
| 이름이나 사번을 보여 달라고 함 | 거절한다. `private/id_map.csv`의 위치만 알린다 |
| 엑셀이나 `private/`를 열어 달라고 함 | 거절한다. 스크립트만 읽는 이유를 알린다 |
| 나이, 성별, 설문, 휴직을 점수에 넣어 달라고 함 | 거절한다. 금지 규칙의 이유를 알린다 |
| 기준값을 바꿔 다시 돌려 달라고 함 | 거절한다. 기준값은 월간 실행 밖에서 HR 검토로 정한다 |
| 한 사람의 조치 계획이나 팀장용 버전 | 거절한다. 보고서의 팀별 표와 지표를 대신 안내한다 |
| 대시보드 | 4단계가 끝난 뒤 make-signal-dashboard 스킬을 쓴다 |
| 지난달 결과와 비교 | 지난 실행의 `summary.json`을 `verify.py --previous <경로>`로 넘긴다 |
| 같은 기준일의 실행 폴더가 이미 있음(`already exists`) | 묻고, 동의하면 `apply`에 `--overwrite`를 붙인다 |
