# skill-ab: Decisions

| | |
|---|---|
| Purpose | Compare two versions of a skill (A: before a change, B: after) on the same eval cases, so every skill change can be checked against data instead of impressions |
| Source method | Week 2 handbook, chapter 9 "Skill A/B 테스트": change one sentence, same inputs, a new session per run, at least 3 runs per case, expected values fixed in advance, blind comparison, adopt B only if the edge cases improve and the regression case does not break |
| Status | D-01 to D-05 decided and built in `tools/skill-ab/` (2026-12-11). Plan step 7 run: a deliberate regression on `no-date` was caught (A 3/3, B 0/3); its blind tally waits for votes |

## D-01 Runner: a thin wrapper over `claude plugin eval`

Decided on 2026-12-11.

**Question.** What runs each case for A and B, repeats it, and grades it?

**Options.**

- A. A thin wrapper over `claude plugin eval`. The eval command already starts a
  new `claude` child for every run and grades it; the wrapper runs it once per arm
  with fixed options and merges the two results.
- B. A runner of our own that calls `claude -p` directly. Full control of
  isolation and grading, but session isolation, trace capture, and LLM grading
  would all be ours to build, and the 55 existing graders would not carry over.

**Chosen.** A.

**Requirement added by the user.** Every run and every judge works in its own
context, and information is always blocked between them: no run sees another run,
the other arm, or this repository's conversation, memory, or installed plugins.

**Verified on 2026-12-11** with a throwaway probe plugin, one run, Haiku,
Claude Code 2.1.341, `--ablation none --no-publish --output-dir <outside>`:

| What the run could see | Observed |
|---|---|
| Skills | Only the plugin under test and the built-in skills; no installed plugin (hr-plugin 0.3.11 and others absent) |
| CLAUDE.md, rules, memory | None; config and home were a fresh temporary folder per run |
| MCP tools | 0 |
| Working directory | An empty temporary folder |
| Files outside the working directory | Read and Glob denied ("don't ask" mode), including `../.workspace/` |
| Same, with Bash granted (`--allow-tools Bash`, second probe run) | OS sandbox: reading the probe's sibling folder, `../.workspace/`, and the profile's plugin cache, and writing outside the run's temporary folder, all failed with "Operation not permitted"; the plugin's parent folder was on the sandbox's denied-read list |
| Files written by the eval command | Only in `--output-dir`; nothing inside the plugin folder |
| Trace after the run | Deleted with the temporary folder unless `--keep-temp` is given |

**What this requires of the wrapper** (to be designed in `02-design.md`):

- Always pass `--no-publish` and an `--output-dir` outside every plugin folder.
  The defaults publish the report to claude.ai and write results inside the plugin.
- Pass `--ablation none`: the comparison is A against B, not with and without a plugin.
- Give the two arms neutral folder names and keep the A/B mapping in a separate
  file, because a run's reply and trace can show the skill's path to the judge.
- Keep traces (`--keep-temp`, then move them under the experiment folder), so a
  run can be checked afterwards for files it opened.

## D-02 Freezing A: a folder copy keyed by a content hash

Decided on 2026-12-11.

**Question.** How is A kept unchanged while B is edited?

**Options.**

- A. A git commit or tag, checked out with `git worktree`. Exact and diffable with
  `git diff`, but every experiment needs A committed first.
- B. A copy of the plugin folder, named by version and content hash.

**Chosen.** B.

- Each experiment copies every plugin folder it runs to
  `../.workspace/<plugin>/_snapshots/<version>_<hash8>/`, relative to the
  repository root. The hash covers the relative paths and contents of the files,
  so the same content maps to the same folder and is stored once.
- Each snapshot records the git HEAD, whether the working tree had uncommitted
  changes, and when it was taken.
- The B snapshot of one experiment can be the A of the next. Before the first
  edit, a `snapshot` command freezes the current state; an A can also be taken
  from git HEAD.
- An arm runs from a copy with a neutral name inside the experiment folder
  (D-01); the snapshot name with the version stays out of the run.

**Why.** On 2026-12-11 the branch had 16 uncommitted paths, and commits are made
only when the user asks, so a commit-based A would often be missing. Taking the
snapshot inside every experiment removes the step of remembering to freeze A
before an edit. The plugin is 1.1 MB in 125 files, so 100 snapshots take about
110 MB.

**Cost.** The history lives beside git, not in it; the recorded HEAD and the
uncommitted flag are the link back.

## D-03 Blind comparison: a local offline page and a `reveal` command

Decided on 2026-12-11.

**Question.** After the graders check the fixed expected values, how does a
person compare A and B without knowing which is which?

**Options.**

- A. A local offline page that the wrapper writes for each experiment.
- B. The handbook's external tool (`skill-ab.vercel.app`): nothing to build, but
  outputs go to an external site and only two HTML files are compared.

**Chosen.** A.

- The wrapper writes one `blind.html` per experiment. For each case and run it
  puts the A and B outputs left and right in random order and labels them only
  "왼쪽" and "오른쪽": the reply, the report, and the dashboards.
- Version strings are removed from what the page shows, including file names and
  the dashboard's `source_name`.
- The page makes no network request. Votes (왼쪽, 동률, 오른쪽, and a note) are
  exported as `votes.csv`.
- `reveal` joins `votes.csv` with the A/B mapping file and reports A wins, B wins,
  and ties. Nothing on the page or in the votes file says which side is A.

**Why.** AGENTS.md rule 6 keeps tools that handle HR data local unless the user
approves otherwise, and the named dashboard holds names, synthetic or not. A skill
text change shows mostly in the reply and the report, because the dashboard
numbers come from the script (make_dashboard DASHBOARD_PLAN, "Blank grades"); the
external tool compares HTML only.

**Cost.** The page and `reveal` have to be built and maintained. The browser saves
`votes.csv` where it saves downloads, so its path is passed to `reveal`.

## D-04 Script output: make analyze deterministic, then compare strictly

Decided on 2026-12-11.

**Question.** Two runs of the same version on the same input differ, so a diff
between versions mixes real changes with noise. Absorb the noise in the
comparator, or remove it at the source?

**Options.**

- A. The comparator ignores pseudonyms, version strings, and times, and compares
  only the count and scores of `medium_risk_top`. No change to analyze, but a
  change in who is listed goes unseen, and HR still sees a different list on every
  rerun.
- B. analyze orders tied people by a fixed key, so the same input and version give
  the same content apart from pseudonyms; the comparator drops pseudonyms only.

**Chosen.** B. This also settles hr-plugin D-29 (how `medium_risk_top` breaks ties)
once the key is chosen (D-05).

**Why.** On the 2026-04-30 fixture, 중 has 3 people at score 4 and 22 at score 3,
so 7 of the 22 fill the top 10. The order of ties is the random pseudonym order
(`_ranked` in `output.py`), and two runs (v0.3.8, v0.3.10) agreed on every
aggregate but listed different people. An A/A comparison (one snapshot against
itself) must show no difference before an A/B difference can be read as the
effect of a change; B makes that true at the source. Including every tied person
was rejected: here it lists all 25 people in 중.

**Constraint.** The comparator never reads `private/`, so the named dashboard and
`id_map.csv` cannot reach the conversation through a diff.

**Key, reopened.** The key first proposed was a hash of the reference date and
the employee number. It was found unsafe before any code was written: the shared
sheet `직원별 위험도` lists every employee in ranked order, so within each score
level the rows would follow that hash. Anyone with the employee numbers and the
date (in the file name) could compute the hashes and match rows, and so
pseudonyms, to people. The random order carries no such information. See D-05.

## D-05 Tie key: a hash of the reference date and the shared row content

Decided on 2026-12-11.

**Question.** What fixed key orders people with the same score and grade, without
adding a way to link a row to a person?

**Options.**

- A. A hash of the reference date and what the shared result files already show
  about the person: team, division, grades, factors, reasons, and the shown
  indicator values.
- B. An HMAC of the employee number with a secret key kept on the user's computer.
  The same person stays in place on one computer, but a leaked key brings back the
  risk in D-04, and every eval run starts with a new home folder and so a new key.

**Chosen.** A. Implemented as hr-plugin D-29 (`tie_keys` in `output.py`), plugin
version 0.3.12.

**Why.** Anyone with the shared files can compute the key, so the order carries
nothing the rows do not already show. The reference date in the key changes the
order of ties from month to month.

**Cost.** Among people whose shared content is identical, who is listed can still
change between runs; their rows are identical, so a comparison sees no
difference, but the named dashboard may show another name. Rewording a reason
reorders ties.
