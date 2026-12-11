# hr-plugin 계획

hr-plugin이 무엇을 왜 만드는지, 지금 어디까지 왔는지, 다음에 무엇을 할지를 적는다.
세부 내용은 여기에 다시 쓰지 않고 두 문서를 가리킨다.

- 스킬과 스크립트가 지켜야 하는 내용: [SPEC.md](SPEC.md)
- 규칙마다 그렇게 정한 이유: [DECISIONS.md](DECISIONS.md)

이 문서의 요약이 두 문서와 다르면 두 문서가 맞다. 그때는 이 문서를 고친다.

## 문서 지도

| 문서 | 읽는 사람 | 담는 내용 | 언어 |
|---|---|---|---|
| [README.md](README.md) | 플러그인을 설치해 쓰는 사람 | 설치, 사용법, 결과 파일, 개인정보 | 영어 |
| PLAN.md (이 문서) | 방향을 정하는 사람 | 목표, 핵심 규칙 요약, 현재 상태, 남은 일 | 한국어 |
| [SPEC.md](SPEC.md) | 스킬과 스크립트를 고치는 사람 | 입력, 지표, 점수, 스크립트 계약, 보고서 형식, eval | 영어 |
| [DECISIONS.md](DECISIONS.md) | 규칙의 이유가 궁금한 사람 | 주제별 규칙과 이유 | 영어 |
| [DEVELOPMENT.md](DEVELOPMENT.md) | 플러그인을 개발하는 사람 | 테스트, 실행 이름, eval 실행, 버전 올리기 | 영어 |
| [DASHBOARD_PLAN.md](skills/make_dashboard/DASHBOARD_PLAN.md) | make-dashboard를 고치는 사람 | 대시보드 스킬의 계획 | 영어 |

---

## 1. 목표

매달 초 HR 담당자가 인사 엑셀을 주면, 스킬이 세 가지를 돌려준다
([SPEC 1장](SPEC.md#1-goal)).

- 직원과 조직을 **상 / 중 / 하**로 나눈 위험도 표. 대상은 기준일 뒤 90일 안의 자발적
  퇴사다 ([예측 대상](DECISIONS.md#prediction-target)).
- 3줄 요약 보고서.
- 등급마다 붙는 근거.

결과 파일에는 이름과 사번이 없다.

### 하지 않는 일

- 결과를 인사평가, 보상, 징계의 근거로 쓰지 않는다. HR 면담과 업무량 점검에 쓴다.
- 한 사람을 위한 조치 계획을 만들지 않는다. 요인마다 일반적인 조치 방향 하나를 준다.
- 팀장용 버전을 만들지 않는다. 결과는 HR 담당자만 본다
  ([결과를 보는 사람](DECISIONS.md#who-sees-the-results)).

---

## 2. 스킬 구성

| 스킬 | 하는 일 | 자세한 내용 |
|---|---|---|
| `analyze-hr-attrition-risk` | 인사 엑셀로 위험도를 매기고 결과 엑셀과 보고서를 만든다 | [SPEC.md](SPEC.md) |
| `make-dashboard` | 결과 엑셀로 오프라인 HTML 대시보드 두 개(HR용, 공유용)를 만든다 | [DASHBOARD_PLAN.md](skills/make_dashboard/DASHBOARD_PLAN.md), [대시보드 데이터](DECISIONS.md#dashboard-data) |

---

## 3. 분석이 진행되는 순서

숫자는 스크립트가 만들고, 해석과 글은 Claude가 쓴다. Claude는 원본 엑셀을 열지
않는다 ([개인정보 경계](DECISIONS.md#privacy-boundary)).

1. 스크립트 `analyze`가 엑셀을 읽는다. 허용한 시트와 열만 읽고, 기준일 뒤의 행은 잘라
   낸다 ([SPEC 7장](SPEC.md#7-input-contract)).
2. 스크립트가 지표 6개를 계산하고, 요인 6개로 점수와 등급을 매긴다
   ([SPEC 8장](SPEC.md#8-features-factors-and-grades)).
3. 퇴사 기록 시트가 있으면 등급을 실제 퇴사와 비교한다
   ([SPEC 9장](SPEC.md#9-backtest)).
4. 스크립트가 가명ID만 담긴 분석 파일과 결과 엑셀을 쓴다. 가명ID와 사번의 대응표는
   `private/`에 따로 둔다 ([SPEC 11.4](SPEC.md#114-run-folder-and-file-names)).
5. Claude가 분석 파일만 읽고 한국어 보고서를 쓴다
   ([SPEC 6장](SPEC.md#6-procedure), [12장](SPEC.md#12-report-format)).
6. 스크립트 `check`가 보고서를 검사한다. 식별자가 없는지, 숫자가 분석 파일과 같은지,
   형식이 맞는지 본다. 통과한 뒤에만 사용자에게 답한다
   ([SPEC 11.7](SPEC.md#117-result-check)).
7. 사용자가 원하면 `make-dashboard`가 결과 엑셀로 대시보드를 만든다.

---

## 4. 핵심 규칙

규칙을 한 줄로 줄인 표다. 정확한 내용은 명세를, 이유는 결정을 본다.

| 규칙 | 명세 | 이유 |
|---|---|---|
| 기준일 뒤 90일 안의 자발적 퇴사를 예측한다. 해고, 계약 만료, 정년은 뺀다 | [1장](SPEC.md#1-goal) | [예측 대상](DECISIONS.md#prediction-target) |
| 입력은 허용한 시트와 열만 읽는다 | [7장](SPEC.md#7-input-contract) | [입력 구조](DECISIONS.md#input-layout) |
| Claude는 원본 엑셀과 `private/`를 열지 않는다. 결과에는 실행마다 바뀌는 가명ID만 쓴다 | [13장](SPEC.md#13-privacy-and-fairness-guardrails) | [개인정보 경계](DECISIONS.md#privacy-boundary) |
| 설문 응답, 휴직 상태, 보호 속성(성별, 나이 등)은 읽지도 보여 주지도 않는다 | [13장](SPEC.md#13-privacy-and-fairness-guardrails) | [쓰지 않는 데이터](DECISIONS.md#data-never-used) |
| 퇴사 기록은 백테스트에만 쓴다. 가중치나 기준값을 거기에 맞추지 않는다 | [9장](SPEC.md#9-backtest), [8.6](SPEC.md#86-changing-the-rules) | [퇴사 기록 사용](DECISIONS.md#use-of-labels) |
| 점수는 걸린 요인의 점수를 더한 값이다. 등급은 고정 기준으로 나누고, 상은 대상의 10%를 넘지 않는다 | [8.3](SPEC.md#83-score-and-grade), [10장](SPEC.md#10-constants-and-their-reasons) | [점수와 등급](DECISIONS.md#scoring-and-grades) |
| 요인은 6개로 고정한다. 월간 실행에서 더하거나 빼지 않는다 | [8.2](SPEC.md#82-factors) | [요인 목록](DECISIONS.md#factor-list) |
| 점수와 등급이 같은 사람의 순서는 실행마다 같다 | [8.3](SPEC.md#83-score-and-grade) | [동점자 순서](DECISIONS.md#order-of-tied-people) |
| 기준일은 사용자가 쓴 날짜, 파일 이름, `as_of`, 지난달 말일 순서로 정한다. `as_of`와 다르면 멈춘다 | [11.1](SPEC.md#111-commands) | [기준일](DECISIONS.md#reference-date) |
| 5명 미만인 팀은 본부 단위로 합친다 | [8.4](SPEC.md#84-teams) | [결과를 보는 사람](DECISIONS.md#who-sees-the-results) |
| 결과는 플러그인 폴더 안에 쓰지 않는다. 개발 중 결과는 저장소 밖 `.workspace/`에 둔다 | [5장](SPEC.md#5-runtime-and-paths) | [출력 위치](DECISIONS.md#output-locations) |
| 실행 폴더와 파일 이름에 기준일을 붙인다. 버전이 0.x인 동안은 버전과 재실행 번호도 붙인다 | [11.4](SPEC.md#114-run-folder-and-file-names) | [실행 이름](DECISIONS.md#run-names) |
| Python 3.11 이상, 표준 라이브러리만 쓴다. 네트워크를 쓰지 않는다 | [5장](SPEC.md#5-runtime-and-paths) | [의존성](DECISIONS.md#dependencies) |
| 스크립트를 실행해도 플러그인 안에 `__pycache__/`가 생기지 않는다 | [5장](SPEC.md#5-runtime-and-paths) | [바이트코드 금지](DECISIONS.md#no-bytecode-in-the-plugin) |
| 한 개념에 한 용어만 쓴다. 스킬 문서, 보고서, 이 문서는 한국어다 | [4장](SPEC.md#4-terms) | [용어와 언어](DECISIONS.md#terms-and-language) |
| 스킬 이름은 동사로 시작한다 | [2장](SPEC.md#2-skill-metadata) | [스킬 이름](DECISIONS.md#skill-name) |
| eval 케이스와 그 입력(합성 엑셀)은 플러그인의 `evals/`에 함께 둔다 | [14장](SPEC.md#14-evaluations) | [eval 케이스와 입력](DECISIONS.md#eval-cases-and-inputs) |
| 파일 내용은 그 파일을 읽어 채점한다. 열면 안 되는 파일은 도구 호출마다 검사한다 | [14장](SPEC.md#14-evaluations) | [grader](DECISIONS.md#eval-graders) |

---

## 5. 현재 상태

- **버전**: 0.x, 개발 단계다. 정확한 값은 `.claude-plugin/plugin.json`에 있다.
- **구현**: 두 스킬 모두 구현했다. 스킬 문서, 참고 문서, 스크립트가 있다
  ([SPEC 15장](SPEC.md#15-package-layout)).
- **테스트**: 스크립트 테스트, eval 입력 테스트, grader 테스트가 있다. 돌리는 방법은
  [DEVELOPMENT.md](DEVELOPMENT.md)에 있다.
- **eval**: 분석 7개, 대시보드 4개 케이스가 있다. 지금 grader로 전체를 돌린 결과는
  아직 기록하지 않았다.
- **데이터**: 테스트와 eval은 모두 합성 엑셀 하나로 한다
  ([SPEC 17장](SPEC.md#17-appendix-the-synthetic-workbook)).
- **기준값**: 지금 값은 합성 회사의 분포에서 정했다. 실제 회사는 HR 검토를 거쳐 자기
  값을 정해야 한다 ([SPEC 10장](SPEC.md#10-constants-and-their-reasons)).

---

## 6. 남은 일

| 순서 | 일 | 끝났다고 보는 기준 |
|---|---|---|
| 1 | 지금 grader로 eval 11개를 모두 돌리고 결과를 기록한다 | `evals/analyze-hr-attrition-risk/RESULTS.md`에 지금 버전의 결과가 있다 |
| 2 | Haiku, Sonnet, Opus로 eval을 돌린다 | 세 모델에서 모든 케이스와 트리거 테스트가 통과한다 ([SPEC 14장](SPEC.md#14-evaluations)) |
| 3 | `tools/workspace/workspace.sh`를 누가 언제 부를지 정한다 | 개발 문서와 저장소 규칙(`AGENTS.md`)이 같은 위치를 말한다 ([출력 위치](DECISIONS.md#output-locations)) |
| 4 | `DASHBOARD_PLAN.md`를 명세와 결정으로 정리한다 | 이력과 결정 번호 없이 지금 규칙만 남는다 |
| 5 | 두 버전의 결과를 비교하는 도구를 저장소에 넣는다 | 도구와 사용법이 `tools/` 아래에 있다 |
| 6 | 1.0.0으로 올리는 기준을 정한다 | 기준이 이 문서에 적혀 있다 |

실제 데이터로 돌리기 전에 반드시 끝내야 하는 일은 두 가지다
([SPEC 16장](SPEC.md#16-open-items)).

- HR이 가중치와 기준값을 검토한다.
- HR 또는 법무가 목적, 고지, 보존 기간을 검토한다.

### 검토 중인 방향

다른 실험(hr-insight 플러그인)은 퇴사자를 중심으로 여러 지표를 분석해 점수를 만들었다.
그 방법을 코드 대신 스킬 지침으로 옮겨, Claude가 지침을 따라 분석하게 할 수 있는지
검토하고 있다. 채택하면 [퇴사 기록 사용](DECISIONS.md#use-of-labels),
[요인 목록](DECISIONS.md#factor-list), [개인정보 경계](DECISIONS.md#privacy-boundary)
결정을 다시 정해야 한다.

---

## 7. 규칙을 바꿀 때

1. [DECISIONS.md](DECISIONS.md)의 해당 절을 새 규칙과 이유로 다시 쓴다. 예전 내용은
   남기지 않는다. 이력은 git에 있다.
2. [SPEC.md](SPEC.md)의 해당 절을 고친다.
3. 스크립트, `SKILL.md`, 참고 문서를 고치고 테스트를 맞춘다.
4. 행동이 달라지면 eval 케이스와 grader를 고친다.
5. 이 문서의 4장 표와 6장을 고친다.
6. 버전을 올린다. 방법은 [DEVELOPMENT.md](DEVELOPMENT.md)에 있다.
