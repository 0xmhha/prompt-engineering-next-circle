# Contributing

Thanks for your interest. This repository is both a study log and a set of
installable artifacts, so contributions are welcome in either form: a correction
to a note, a new prompt, or a fix to a plugin.

## Workflow

1. Open an issue first for anything larger than a typo, so the direction can be
   agreed before work starts.
2. Branch from an up-to-date `main`. Never commit to `main` directly.
3. Open a pull request against `main`. Fill in the template.
4. A pull request is merged after review. Squash merge is the default.

### Branch names

`<type>/<short-description>` in lowercase kebab case, using the same types as
commit messages.

```
docs/hr-insight-spec
feat/hr-insight-risk-skill
fix/dashboard-filter-reset
```

### Commit messages

[Conventional Commits](https://www.conventionalcommits.org/): `type: summary` or
`type(scope): summary`, imperative mood, in English.

| Type | Use for |
|---|---|
| `feat` | A new skill, plugin, tool, or capability |
| `fix` | A bug fix |
| `docs` | Notes, specs, READMEs |
| `refactor` | Code change that keeps behavior |
| `test` | Tests and fixtures |
| `chore` | Tooling, configuration, repository housekeeping |

Keep the body short. List the key changes as bullets when there are several.

## Spec-driven development

Practice projects start from documents, not code. Each project gets a folder
under [`docs/specs/`](docs/specs/) that records decisions, requirements and
design before implementation begins. See that folder's README for the sequence.

## Writing conventions

- **Language.** English by default. Korean is used only where intended, and
  bilingual prompts use `name.en.md` / `name.ko.md`.
- **Sources.** Notes that summarize an external guide link to the original and
  state when it was read. Summaries are written in your own words; do not paste
  copyrighted material.
- **Prompts.** One prompt per file. Start with a short header stating purpose,
  target model, and expected input/output.

## Data and secrets

- Never commit real personal data. Use synthetic data, or mask real data with the
  tools in [`tools/`](tools/) before it leaves your machine.
- Never commit credentials. Run a secret scanner (for example
  [gitleaks](https://github.com/gitleaks/gitleaks) or betterleaks) on staged files
  before committing.
- See [SECURITY.md](SECURITY.md) for how to report a problem.

## Code quality

Each plugin and tool states its own lint, format and test commands in its README.
A pull request should pass them before review.

## Code of conduct

Participation is covered by the [Code of Conduct](CODE_OF_CONDUCT.md).
