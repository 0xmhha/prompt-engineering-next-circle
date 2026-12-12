# skill-ab: Requirements

Status: agreed and built (2026-12-11). Decisions are cited as D-xx from
`00-decisions.md`.

## Who and why

The user develops the skills in `plugins/` and changes them often: a sentence in
`SKILL.md`, a reference file, or a script. Each change should be judged on data,
not impressions: run the version before the change (A) and after it (B) on the
same cases, several times each, against expected results fixed in advance, and
keep every experiment so that versions can be compared over time.

The method follows chapter 9 of the Week 2 handbook ("Skill A/B 테스트"), adapted to
skills whose numbers come from scripts (D-04).

## What "done" means

| ID | Requirement | How it is checked |
|---|---|---|
| R-1 | One command compares A and B for one skill on chosen eval cases and writes a verdict per case: A wins, B wins, tie, or hold | A run on one case produces `verdict.md` with pass counts for both arms |
| R-2 | Every run is a separate `claude plugin eval` child: no run sees another run, the other arm, this conversation, the user's memory, or installed plugins (D-01) | The probe results in D-01 hold for the real runs: each trace shows only the arm under test |
| R-3 | A is frozen before B is edited, as a hash-named copy of the plugin folder with its git HEAD and uncommitted flag (D-02) | Two snapshots of unchanged content get the same folder; a one-byte change gets a new one |
| R-4 | Script output is compared directly for A and B on fixed fixtures, pseudonyms masked, and only after an A/A check of each arm shows no difference (D-04) | 0.3.11 fails the A/A check, 0.3.12 passes (already observed on 2026-12-11) |
| R-5 | A local offline page lets a person compare A and B outputs without knowing which is which, exports votes, and `reveal` turns votes into A wins, B wins, ties (D-03) | The page makes no network request and shows no arm name or version |
| R-6 | Expected results are fixed before the run: the experiment records a hash of the eval cases and graders it used | Editing a grader between runs of one experiment is reported |
| R-7 | The verdict says whether B may be adopted: no regression case gets worse, and every target case improves or holds at full pass. It never changes the skill itself | The rule is unit-tested on a table of pass counts |
| R-8 | Every experiment is kept under `../.workspace/<plugin>/<skill>/ab/`, with an index of experiments | Two experiments leave two folders and two index lines |
| R-9 | Nothing is published or sent anywhere but the Claude API used by the runs: `--no-publish` is always passed, and the tool refuses an output folder inside any plugin | A test fails if the eval command line lacks `--no-publish` |
| R-10 | `private/` is never read or copied by the tool, and nothing it prints or writes holds an identifier | A test plants a marker in `private/` and checks it appears nowhere in the experiment |
| R-11 | Before starting, the tool prints how many runs it will make; `--max-cost-usd` is passed through | Shown in the dry-run output |

## Scope

- Any plugin in this repository whose skills have eval cases in the
  `claude plugin eval` format. hr-plugin is the first user.
- Synthetic fixtures only (AGENTS.md rule 5).
- The tool lives in `tools/skill-ab/`, because it serves any plugin (AGENTS.md
  "Where things go"); results stay outside the repository.

## Non-goals

- Adopting B or editing a skill automatically. The verdict is a recommendation.
- Comparing models (handbook chapter 10). `--model` is passed through, but a
  model comparison is a separate design.
- Grading for the user by an LLM in a side-by-side, pairwise way. The graders
  judge each run on its own; the pairwise comparison is the person's (D-03).

## Known prerequisite

The 11 existing eval cases could not run: every `place-files.sh` copied from a
`files/` folder that did not exist, and `claude plugin eval` refuses eval folders
inside `skills/`. Step 1 of `03-plan.md` fixes both (hr-plugin D-30).
