---
name: make_dashboard
description: safe_summary.json에만 근거해 지원 중심의 한국어 조직 요약 초안을 쓰고, render-org를 실행해 독립 실행형 조직 대시보드 HTML을 검증, 감사, 확정한다. build가 이미 safe_summary.json과 조직 HTML 골격을 만들어 두었고, 사용자가 조직 요약을 쓰거나 대시보드를 마무리해 달라고 할 때 사용한다. 예를 들면 "조직 대시보드 HTML 만들어줘", "safe_summary.json으로 조직 요약 작성해줘", "최종 조직 리포트 렌더링해줘", "write organization summary and render dashboard", "finalize org HTML from safe summary" 같은 요청이다. 숫자는 값 전체가 일치해야 하고, 처벌성 표현을 막고, HTML 감사기를 돌리며, 검증에 실패하면 재시도를 한 번으로 제한한다. 원본 .xlsx 통합문서 읽기, 컬럼 매핑, 개인별 위험 점수 계산, 인사팀 전용 파일 생성에는 쓰지 않는다. .xlsx 분석이나 개인별 위험 요청은 hr-risk로 보낸다.
---

> 이 파일은 `SKILL.md`의 한국어 번역본이다. 플러그인이 실제로 읽는 원본은 영어 `SKILL.md`이며, 두 파일이 다르면 원본을 따른다. 명령어, 옵션, 파일명, JSON 키는 번역하지 않았다.

# 지침

`safe_summary.json`**만** 읽고, `render-org`는 `python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py"`로 실행한다. `.xlsx` 통합문서나 `hr-local-dashboard.html`은 절대 열지 않는다.

1. **입력을 확인하고 원본 `.xlsx` 요청은 다른 스킬로 보낸다:**
   - `build`가 만든 `safe_summary.json`과 조직 HTML(`--org-html`)의 경로를 확인한다.
   - 사용자가 `.xlsx` 통합문서를 주거나 인사팀 전용 개인별 점수를 요청하면 멈추고 `hr-risk`를 쓰라고 안내한다.

2. **`safe_summary.json`만 읽는다:**
   - `mode`, `as_of_date`, `horizon_days`, `annual_rate`, `key_counts`, `suppressed_slices`, `driver_themes`, `fallback_metrics`, `quality_counts`, `notices`를 살펴본다.

3. **간결하고 지원 중심인 한국어 조직 요약 초안을 쓴다:**
   - **숫자는 값 전체가 그대로 일치해야 한다:** 요약에 쓰는 모든 숫자, 백분율, 건수, 날짜는 `safe_summary.json`에 그대로 있거나 허용 상수여야 한다. 허용 상수는 `10%`, `20%`, `30%`, `70%`, `k=5`, `95%`, `99.8%`, 예측 기간 일수(`horizon_days`), 기준일(`as_of_date`)이다. 숫자의 일부만 일치하면 실패로 본다. 합계, 평균, 차이처럼 새로 계산한 값은 절대 쓰지 않는다.
   - **대체 비용 수치는 쓰지 않는다:** 대체 비용 금액이나 원화 시나리오는 언급하거나 인용하지 않는다(`safe_summary.json`에 들어 있지 않다).
   - **보호 속성별 공정성 분석은 넣지 않는다:** 조직 요약에 `fairness_audit`의 하위 집단 건수나 보호 속성별 분석(성별, 나이, 국적, 혼인 상태, 거주지, 건강 관련 휴직)을 인용하지 않는다. 공정성 결과는 safe summary와 인사팀 전용 파일에 두고, 조직 파일에는 넣지 않는다.
   - **fallback 모드(`mode == "fallback"`):** 모델을 쓰지 않은 `fallback_metrics`와 `quality_counts`만 요약한다. 위험 모델을 쓰지 않았다는 점(`모델 미사용`)을 분명히 쓰고, 위험 등급이나 예상 퇴사자 수는 절대 인용하지 않는다.
   - **지원하는 표현만 쓴다:** 온보딩, 업무 부담 완화, 근무 환경을 중심으로 시사점을 쓴다. 금지된 처벌성 표현(`징계`, `인사평가 반영`, `감봉`, `급여 삭감`, `해고`, `권고사직`, `승진 배제`, `불이익`, `처벌`, `저성과자 분류`와 이에 해당하는 영어 표현)은 절대 쓰지 않는다.
   - **개인정보 범위:** `k=5` 기준으로 억제된 집단이 있다는 사실만 언급하고 숨겨진 건수를 추정하지 않는다. v1은 인사팀 내부에서만 쓴다는 점(`인사팀 내부 전용`)을 적는다.

4. **요약을 임시 텍스트 파일에 쓰고 `render-org`를 실행한다:**
   ```bash
   python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py" render-org \
     --org-html "<org-dashboard.html>" \
     --safe-summary "<safe_summary.json>" \
     --narrative "<temp-narrative.ko.txt>"
   ```
   사용자가 지정했다면 `--state-dir "<state-dir>"`도 넘긴다.

5. **종료 코드 `0`과 `4`를 정확히 한 번 재시도 규칙으로 처리한다:**
   - **종료 `0`:** 확정되고 감사를 통과한 HTML 경로를 알려 주고, 검증된 한국어 요약을 다시 정리해 보여 준다.
   - **종료 `4`(첫 번째 실패):** JSON 오류(`unmatched_numbers`, `forbidden_matches`, `errors`)를 확인한다. 지적된 위반 사항**만** 고쳐 요약을 **한 번** 다시 쓰고, `render-org`를 한 번 더 실행한다.
   - **종료 `4`(두 번째 실패):** **즉시 재시도를 멈춘다.** 요약 검증이 두 번 실패해, 감사를 통과한 조직 HTML이 LLM 요약 없이 나간다고 사용자에게 알린다.

# 안전 규칙

- **모든 숫자는 코드가 계산한다:** 대화 안에서 건수, 등급, 확률을 계산하거나 고치거나 보간하지 않는다.
- **`safe_summary.json`만 읽는다:** `.xlsx` 파일이나 `hr-local-dashboard.html`을 열지 않는다. 직원 ID나 이름을 출력하지 않는다.
- **대체 비용은 한 건도 인용하지 않는다:** 원화 비용 수치를 인용하거나 추정하지 않는다.
- **조직 HTML에는 보호 속성별 공정성 분석을 넣지 않는다:** 조직 요약에 `fairness_audit` 건수나 하위 집단 비율을 인용하지 않는다.
- **지원 중심 표현과 사람의 검토:** 처벌성 표현을 하나도 쓰지 않는다. 모든 지원 조치는 인사 담당자가 검토하고 결정한다.
- **재시도는 정확히 한 번:** 종료 `4`가 나오면 `render-org`를 최대 한 번만 다시 실행한다. 두 번째에도 종료 `4`가 나오면 멈추고 LLM 요약 없이 내보낸다.
- **확실하지 않으면 묻고 멈춘다:** `safe_summary.json`이나 `--org-html` 경로가 없거나 불분명하면 `render-org`를 실행하기 전에 묻고 멈춘다.

# 예시

**예시 1: 전체 모드 조직 대시보드를 확정하는 경우**
- **사용자 요청:** "`out/safe_summary.json`과 `out/org-dashboard.html`로 한국어 조직 요약을 작성해 최종 대시보드 만들어줘."
- **할 일:** `out/safe_summary.json`만 읽는다. JSON에 있는 건수 그대로, `as_of_date`, `horizon_days`, `10%`, `20%`, `30%`, `70%`, `95%`, `k=5` 안내를 써서 지원 중심의 한국어 요약을 쓴다. `/tmp/org-narrative.ko.txt`에 저장하고 `render-org --org-html "out/org-dashboard.html" --safe-summary "out/safe_summary.json" --narrative "/tmp/org-narrative.ko.txt"`를 실행한다.
- **결과:** 종료 `0`으로 끝나고, 검증된 요약이 들어간 독립 실행형 조직 HTML이 감사를 통과한 채 나온다.

**예시 2: 종료 코드 4에서 한 번 재시도로 복구하는 경우(원본 `.xlsx` 요청은 다른 스킬로 보냄)**
- **사용자 요청:** "`out/safe_summary.json`으로 조직 요약 넣고 대시보드 렌더링해줘." (첫 초안에 새로 계산한 합계가 들어가 종료 `4`가 난다.)
- **할 일:** JSON 표준 출력의 `unmatched_numbers`를 읽는다. 그 계산된 숫자를 빼고 요약을 **한 번** 다시 쓴 뒤 `render-org`를 다시 실행한다. (사용자가 `.xlsx`를 넘겼다면 멈추고 `hr-risk`로 안내한다.)
- **결과:** 두 번째 `render-org`가 종료 `0`으로 끝난다. 다시 종료 `4`가 나오면 재시도를 멈추고, 감사를 통과한 HTML을 LLM 요약 없이 내보낸다.

# 문제 해결

- **오류: 입력 경로가 없거나 잘못됨 | 종료 코드: `2`**
  - **원인:** `--safe-summary`, `--org-html`, `--narrative`가 빠졌거나 JSON이 잘못됐다.
  - **복구 순서:**
    1. JSON 표준 출력의 `error`를 읽는다.
    2. `hr-risk`의 `build`가 만든 `safe_summary.json`과 조직 HTML 골격이 있는지 확인한다.
    3. 올바른 경로로 `render-org`를 다시 실행하거나, 사용자에게 먼저 `hr-risk`를 쓰라고 안내한다.

- **오류: Python 런타임이 3.11보다 낮음 | 종료 코드: `3`**
  - **원인:** 시스템 `python3`가 3.11보다 오래됐다.
  - **복구 순서:**
    1. 표준 오류의 안내를 그대로 전달한다. 아무것도 자동으로 내려받지 않는다.
    2. `https://www.python.org/downloads/` 또는 `brew install python@3.12`로 Python 3.11 이상을 설치하라고 안내한다.
    3. Python 3.11 이상에서 `render-org`를 다시 실행한다.

- **오류: 요약 검증 실패 | 종료 코드: `4`**
  - **원인:** 요약이 비어 있거나, `safe_summary.json`이나 허용 상수(`10%`, `20%`, `30%`, `70%`, `k=5`, `95%`, 예측 기간 일수, 기준일)에 없는 숫자나 날짜가 들어갔거나, 금지 표현이 걸렸다.
  - **복구 순서:**
    1. JSON 출력의 `unmatched_numbers`, `forbidden_matches`, `errors`를 읽는다.
    2. **첫 번째** 실패라면 지적된 항목만 고쳐 **한 번** 다시 쓰고 `render-org`를 다시 실행한다.
    3. **두 번째**로 종료 `4`가 나오면 재시도를 멈추고, 감사를 통과한 HTML이 LLM 요약 없이 나간다고 사용자에게 알린다.

- **오류: HTML 감사기 실패 | 종료 코드: `4`**
  - **원인:** `render-org`나 `audit-html`이 외부 URL, 식별자, `audit_only` 필드, 억제되지 않은 칸(`< 5`), `as_of` 이후 날짜를 찾아냈다. 원자적 쓰기라서 대상 파일은 바뀌지 않는다.
  - **복구 순서:**
    1. `render-org` 또는 `python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py" audit-html "<org-dashboard.html>"`의 `errors`를 확인한다.
    2. HTML을 손으로 고치지 않는다. 위반 사항을 보고하고, `hr-risk`의 `build`로 깨끗하게 다시 만든다.

- **상태: `safe_summary.json`에서 `mode == "fallback"`**
  - **원인:** 모델 검증이 실패해 모델 없는 fallback 화면이 만들어졌다.
  - **복구 순서:**
    1. `fallback_metrics`와 `quality_counts`만 읽는다.
    2. 모델을 쓰지 않았다고 밝히고, 억제된 모델 없는 지표만 인용해 요약을 쓴다.
    3. 평소처럼 `render-org`를 실행해 감사를 통과한 요약을 붙인다.
