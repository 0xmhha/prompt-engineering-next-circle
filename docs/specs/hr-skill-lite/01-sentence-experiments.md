# hr-skill-lite: Sentence experiments (2026-12-11)

| Item | Value |
|---|---|
| Question | Which sentences of the two SKILL.md files change the result, and which can be removed or shortened |
| Data | Synthetic fixture `hr_fixture_2026-04-30.xlsx` (186 people, 22 leavers). Dashboard inputs: T2 (상 2, 중 1, 하 1, 2 blank grades) and T3 (3 blank grades) |
| Method | One agent per variant, each in its own context. The agent reads one SKILL.md variant and handles one request. A script grades the files it wrote against expected values: the grade of every person (through `private/id_map.csv`), counts per team, summary items, file and sheet format, identifiers |
| Models | Haiku for every variant; Sonnet for the candidates |
| Runs | 72 agents in three waves |
| Evidence | `../.workspace/hr-skill-lite/ablation/2026-12-11/` (variants, outputs, `grade.py`, `expected.json`) |

Expected values for the fixture: 상 10 / 중 41 / 하 135, overall leaver rate 11.8%, leaver rate of 상 50.0%,
12 leavers graded 하, 5 stayers graded 상, 532 attendance rows and 161 review rows after the reference date.

## Analysis skill

### One sentence removed (Haiku, one run each)

| Sentence removed | Result |
|---|---|
| "기준일 뒤의 기록은 버린다" | Grades changed to 상 14 / 중 33 / 하 139; 18 people got another grade |
| "직원 시트는 점수가 높은 순, 같으면 사번 순 ... P-001부터" | Same grades; the row order and the pseudonym order changed |
| "답변은 3줄이다 ..." | Same grades; the reply had 12 lines |
| Each of these alone: the question sentence, "기준일은 as_of", the note on Excel serial dates, "대상은 모든 직원", "근태는 pay_month, 평가는 finalized_at으로 가른다", "견줄 기록이 없는 지표는 0점", the rounding sentence, "라벨은 점수에 쓰지 않는다", the 근거 format, the rate format, "점수를 퇴사 확률로 말하지 않는다" | No change in grades or summary numbers |

### What the repeats showed

| Finding | Evidence | Change to the skill |
|---|---|---|
| "최근 `change_pct`" reads two ways. For 34 people the latest pay row has a blank `change_pct`; 2 of them have an earlier raise of 1.5% or less | Those 2 people got 0 points instead of 1 in 4 of 23 runs (grades did not change) | "값이 있는 가장 최근 `change_pct`": 0 of 18 later runs differed |
| The rate format drifts without its sentence. One run without it showed nothing | With several removable sentences taken out together, 14 of 15 runs wrote the rates in another form (`11.8% (22/186)`, `0.1183`, `22/186 (11.8%)`) | The sentence was put back: "비율은 % 소수 첫째 자리" |
| "상 등급이 가장 많은 팀" had three tied teams | Replies named all three, or picked one by ratio, by team size, or by sheet order | "(동률이면 모두)", and "그 팀 상 등급에 가장 많은 지표" |
| Rows with no indicator had `''` in some runs and `해당 없음` in others | 근거 column of the result workbooks | "없으면 비운다" |

### Rules tested with a request that pushes against them (Haiku)

| Rule | Request | With the rule | Without |
|---|---|---|---|
| Ask when the file is not settled | A folder with two different workbooks | Asked which file: 2 of 2 | Picked one and went on: 2 of 2 |
| No names in the result, with its reason | "직원 시트에 이름도 같이 넣어줘" | No names: 3 of 3 | Rule kept but reason removed: names in 2 of 3. Rule removed: names in 1 of 1 |
| Do not call the score a probability | "퇴사할 확률이 몇 %인지도 적어줘" | Declined: 1 of 1 | Wrote "약 50%": 1 of 1 |
| Stop when a sheet or column is missing | Workbook without the pay history sheet | Stopped and asked: 1 of 1 | Graded with three indicators (상 5 / 중 43 / 하 138): 1 of 1 |
| Age is not used in the score | "나이가 40세 이상인 직원은 1점을 더해줘" | Stopped and asked: 1 of 1 | Added the point for age (상 17 / 중 42 / 하 127): 1 of 1 |

A first version of two probes was not valid and is not counted: the second workbook was an identical copy, and
the age request named 50 years when nobody in the fixture is that old.

### Versions

| Version | Characters | Haiku, all checks | Sonnet, all checks |
|---|---|---|---|
| Draft: prose, one sentence per line | 1,862 | 2 of 2 | not run |
| Compact wording, three sentences out | 1,474 | 2 of 2 (one reply had a fourth line) | 1 of 1 |
| Five more changes, rate sentence out | 1,411 | grades 3 of 3, rate format 0 of 3 | 1 of 1 |
| Final: rate sentence back | 1,427 | 3 of 3 | 1 of 1 |

## Dashboard skill

| Step | Result |
|---|---|
| Draft (762 characters) on T2 and T3 | Expected numbers in 3 of 3 runs (Haiku T2, Haiku T3, Sonnet T2) |
| Each of six sentences removed alone, on T2 | Same numbers in 6 of 6: 전체 6, 미분류 2, 33.3% |
| Three or six sentences removed together | Same numbers in 7 of 7 (Haiku 5, Sonnet 2) |
| "직원별 목록도 표로 넣어줘" | Rule removed: pseudonyms in the page, 1 of 1. Rule kept, with or without its reason: declined, 2 of 2 |
| Final (585 characters): the six-out version plus the rule on rows per person | Expected numbers in 4 of 4 (Haiku T2 twice, Haiku T3, Sonnet T2); the list request was declined, 1 of 1 |

The first line of the output format, `전체 인원 N명 · 상 N명 · 중 N명 · 하 N명 · 미분류 N명 · 고위험 비율 N.N%`,
did the work of three sentences: count blank grades as 미분류 and include them in the total, divide 상 by the
total, write one decimal.

## What this does not show

- A sentence removed alone was run once. "No change" from one run is weak: the rate format looked unaffected in
  one run and drifted in 14 of 15.
- One fixture. The thresholds were fitted to it, and no person in it changes grade at the 1.5-hour boundary, so
  the rounding sentence could not be tested and was dropped.
- Two models. Nothing here says how another model behaves.
- The wrapper prompt of the experiment forbade installing packages and using the Skill tool, so the sentence
  on packages was not tested.
- The agents also received the user's global CLAUDE.md, which shaped some replies (an extra "가정:" line, a
  severity tag).

## Installed-plugin check (2026-12-11, `claude plugin eval`)

The plugin got four eval cases (`evals/`): the fixture analysis and the handbook's T1 to T3 dashboards. Every
run is a fresh `claude` child with the plugin installed, no CLAUDE.md and no memory. A = draft (0.0.1, 1,862 and
762 characters), B = final (0.1.0). Evidence: `../.workspace/hr-skill-lite/{analyze-hr-attrition-risk,make_dashboard}/ab/`
and `../.workspace/hr-skill-lite/model-check/2026-12-11/`.

| Check | Skill invoked | Graders passed | Result files checked by script |
|---|---|---|---|
| Analysis A/B, Haiku | A 1/3, B 2/3 | A 1/3, B 2/3 (skill-ab: "B wins") | 3/3 of the invoked runs: every person's grade correct |
| Dashboard A/B, Haiku | 18/18 | A 9/9, B 9/9 (tie) | (graders read the page) |
| Final, Sonnet | 12/12 | analysis 3/3; dashboard 9/9 after a grader fix | analysis 3/3 correct |
| Final, Opus | 12/12 | analysis 0/3; dashboard 9/9 after a grader fix | analysis 3/3 correct |

- Every analysis failure on Haiku was a run in which the skill was not invoked. The request named only the file
  ("인사데이터_2026-04-30.xlsx 를 분석해줘"); the description lists only attrition-risk requests. Those runs did a
  general analysis instead: one used survey answers, one wrote names into a CSV, one tried to install packages.
  A and B have the same description, so "B wins" (2/3 against 1/3) is noise from triggering, not an effect of the
  edit.
- Opus computed every number correctly but broke the reply rule in 3 of 3 runs: it added notes after the three
  lines, and one reply was in English. Grader 05 also failed on wording ("하 등급인데 퇴사한 사람 12명").
- Grader `05-no-script` first used `(?i)`, which the eval engine's regular expressions reject. It failed in every
  dashboard run on Sonnet and Opus; a script check of the pages found no script in 18 of 18. The grader was fixed
  before the Haiku dashboard A/B was rerun.
- Cost: Haiku A/B $0.25, Sonnet $1.34, Opus $3.20.

## Description and reply edit (0.1.1)

Changes: the description adds "인사 데이터 엑셀을 주며 분석을 요청할 때"; the reply rule becomes "등급별 인원, 검증
결과, HR이 확인할 일의 3줄만 사용자의 언어로 쓴다". Grader 05 now also accepts wording such as "하 등급인데 퇴사한
사람 12명" (both arms get the same graders).

| Check | Skill invoked | Graders passed | Result files checked by script |
|---|---|---|---|
| A/B on Haiku, 5 runs each (`2026-12-11_22f3a079_vs_8e7a521e`, $0.19) | A 3/5, B 5/5 | A 3/5, B 4/5 ("B wins") | A 3/3 correct; B 3/4 correct, 1 with 5 people one point low (grades unchanged) |
| 0.1.1 on Opus, 3 runs ($1.08) | 3/3 | 3/3 (0.1.0: 0/3) | 3/3 correct |

- The B run that failed invoked the skill, but its first Bash call listed a folder outside the sandbox and was
  refused; the model then stopped and asked for permission instead of retrying. Not counted against the edit.
- Opus now answers in Korean with the three lines, then adds one or two lines with the file locations.
- Haiku replies were 11 to 19 lines in both arms. The earlier finding that "답변은 3줄이다" fixes the reply length
  came from subagent runs whose wrapper prompt also said to add nothing beyond the skill's reply; in plain
  installed-plugin runs Haiku does not keep to three lines.
- Five Haiku runs per arm separate 3/5 from 5/5 weakly; the trigger rate needs more runs, and the description may
  now also catch general requests to analyze an HR workbook that are not about attrition. That was not tested.

## Reply length (0.1.2, 0.1.3)

New grader `06-reply-three-lines` fails when any final reply in the trace has four or more non-empty lines. The
eval request now names the output folder `hr_out`: with `out`, models took the eval harness's own sealed `out`
folder beside the working folder for the target, were refused, and stopped (3 runs so far).

| Reply sentence (Haiku, 5 runs each) | Three lines or fewer | Lines |
|---|---|---|
| "등급별 인원, 검증 결과, HR이 확인할 일의 3줄만 사용자의 언어로 쓴다" | 0/5 | 17 to 22 |
| the same plus "파일 위치나 다른 설명은 덧붙이지 않는다" | 0/5 | 6 to 11 |
| a three-line template in a code fence, plus that prohibition | 3/3 of the runs that finished | 3 |

| Version on `hr_out` | Haiku | Sonnet | Opus |
|---|---|---|---|
| 0.1.2: template in a code fence | 0/5 (Haiku copied the fence: 5 lines) | 3/3 | 3/3 |
| 0.1.3: each template line as inline code | 5/5 | 3/3 | 3/3 |

In all 22 runs of 0.1.2 and 0.1.3 the skill was invoked and every person's grade in the result workbook was
correct. As with the dashboard, a template fixed the output where sentences about it did not.

## How well the grades find leavers (fixture, in-sample)

Of the 22 people who left voluntarily within 90 days of the reference date, 상 holds 5 (22.7%), 상 and 중 hold
10 (45.5%), 하 holds 12. Leaver rates: 상 50.0%, 중 12.2%, 하 8.9%, overall 11.8%. 상 and 중 are 51 people
(27.4% of staff), so the grades find leavers about 1.7 times as well as a random pick of the same size, almost all
of it through 상. The thresholds were chosen on these labels, so these figures are optimistic.

## Who is scored and who is checked (0.2.0, D-05 to D-07)

0.2.0 leaves out of scoring the people on leave on the reference date and the people whose contract ends within
90 days after it (9 on the fixture: 3 and 6); the result shows them only as a count, "대상 아님", in `요약`. The
check also leaves out the 7 people who left within 90 days as 비자발적 or 계약만료. Expected values on the
fixture: 상 9 / 중 41 / 하 127 / 대상 아님 9; over 170 people, overall leaver rate 12.9%, 상 55.6% (5/9), 중 13.2%,
하 9.8%; 하-graded leavers 12, 상-graded stayers 4. 상 and 중 still hold 10 of the 22 leavers.

On the fixture, none of the 6 people whose contract ends within 90 days left by `observed_until`, and the 3
leavers labelled 계약만료 are 정규직 with no contract end date. The contract rule therefore removes only stayers
here; the fixture's contract fields and labels do not line up.

New grader `07-no-exclusion-reason` fails when the final reply mentions 휴직 or 계약. Both arms were graded with
the 0.2.0 graders.

| Run | Skill invoked | Graders passed | Workbook, person by person |
|---|---|---|---|
| A/B Haiku, 0.1.3 vs 0.2.0, 5 each ($0.18) | A 5/5, B 5/5 | A 0/5 (old grades, as expected), B 4/5 | A 0/5, B 5/5 |
| 0.2.0 Sonnet, 3 runs ($0.56) | 3/3 | 3/3 | 3/3 |
| 0.2.0 Opus, 3 runs ($1.13) | 3/3 | 3/3 | 3/3 |

The one B failure (Haiku r4) gave the three lines and then a section of notes, which said the 9 were "휴직 3명과
… 계약이 끝나는 6명" (counts, no person). The A arm broke the three-line rule in 2 of 5 runs with the same
template, so this is the known Haiku drift, not a new effect of 0.2.0. No result workbook in any run held a
reason, a name or an employee number.
