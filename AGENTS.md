# Agent Instructions

Working rules for coding agents (Claude Code, Codex, Gemini CLI, and others) in
this repository. `CLAUDE.md` imports this file; configure other agents to read it
as their context file.

## What this repository is

A prompt-engineering study log plus installable artifacts built from it:
plugins, skills, system prompts, and shared tools. See `README.md` for the layout.

## Rules

1. **Spec first.** For a practice project, do not write implementation code until
   its plan in `plugins/<plugin>/PLAN.md` is agreed. When a decision is open, ask
   the user; do not pick a direction silently.
2. **Branches and pull requests.** Never commit to `main`. Work on
   `<type>/<description>` branches and open a pull request.
3. **Commits.** Conventional Commits, English, concise. No tool attribution lines.
4. **Language.** English unless the file is intentionally Korean. Bilingual
   prompts use `name.en.md` / `name.ko.md`.
5. **No real personal data.** Use synthetic fixtures only. Never print, commit, or
   send real personal data or credentials anywhere. Data files are gitignored.
6. **Local by default.** Tools that process HR or personal data must not call
   external services unless the user approved it and the tool's README says so.
7. **Self-contained plugins.** Claude Code copies an installed plugin into its
   cache, so files outside the plugin directory are not available at runtime.
   A plugin must not reference `../` paths; shared code reaches it through a
   documented packaging step.
8. **Nothing generated inside a plugin.** The cache copy takes the whole plugin
   folder, gitignored files included. Run results and skill eval workspaces go
   outside `plugins/` (see the table below), never beside a skill, even when a
   tool such as skill-creator defaults to that.

## Where things go

| Content | Location |
|---|---|
| Study notes | `docs/learning/` |
| Summaries of vendor guides | `docs/references/` |
| Decisions, requirements, design for a plugin | `plugins/<plugin>/PLAN.md` |
| Installable plugins | `plugins/<plugin>/` |
| Standalone system prompts | `prompts/` |
| Shared tools used by more than one project | `tools/<tool>/` |
| Tests, answer keys and experiment code that is not shipped | `experiments/<plugin>/<skill>/` |
| Results of running a plugin's skills | `../.workspace/<plugin>/<skill>/` |
| Skill eval workspaces from skill-creator | `../.workspace/<plugin>/<skill>/` |
| Frozen plugin versions for A/B comparison | `../.workspace/<plugin>/_snapshots/` |
| A/B experiments of a skill change (`tools/skill-ab`) | `../.workspace/<plugin>/<skill>/ab/` |

`../.workspace/` is relative to the repository root, so it sits outside the git
repository. Runs of successive skill versions accumulate there and can be compared.
Pass it as the skill's output location; a plugin's own default (such as `out/<skill>/`)
stays as it is for end users.

Exception: when a user runs `hr-plugin`'s `monthly-report`, its run folder is
`out/hr-plugin/monthly-report/<run name>/` under the folder Claude Code was started
in, as the skill says. Do not move it to `../.workspace/`; the sandbox may not allow
writes there, and `out/` is gitignored.

Before editing a skill, snapshot its plugin with `tools/skill-ab` (see its README).
Before adopting the change, run the tests in `experiments/<plugin>/<skill>/`. When
that folder has an answer key, also run the skill and compare its result with the key.
