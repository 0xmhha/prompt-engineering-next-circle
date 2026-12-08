# Agent Instructions

Working rules for coding agents (Claude Code, Codex, Gemini CLI, and others) in
this repository. `CLAUDE.md` imports this file; configure other agents to read it
as their context file.

## What this repository is

A prompt-engineering study log plus installable artifacts built from it:
plugins, skills, system prompts, and shared tools. See `README.md` for the layout.

## Rules

1. **Spec first.** For a practice project, do not write implementation code until
   the relevant documents in `docs/specs/<project>/` are agreed. When a decision
   is open, ask the user; do not pick a direction silently.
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

## Where things go

| Content | Location |
|---|---|
| Study notes | `docs/learning/` |
| Summaries of vendor guides | `docs/references/` |
| Decisions, requirements, design for a project | `docs/specs/<project>/` |
| Installable plugins | `plugins/<plugin>/` |
| Standalone system prompts | `prompts/` |
| Shared tools used by more than one project | `tools/<tool>/` |
| Research and experiment code that is not shipped | `experiments/<project>/` |
