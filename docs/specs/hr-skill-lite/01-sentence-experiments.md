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
