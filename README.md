# prompt-engineering-next-circle

Study notes on prompt engineering, and the plugins, agents, system prompts and
skills built from what was learned.

The repository has two tracks that grow together:

- **Learning** — notes on prompt engineering, mostly from the official guides
  published by AI vendors (Anthropic, OpenAI, Google), plus write-ups of each
  hands-on exercise.
- **Building** — reusable artifacts other people can install or call:
  Claude Code plugins, agent skills, system prompts, and shared tools. Where it
  makes sense, the same artifact is packaged for other coding agents
  (Codex, Gemini CLI) or exposed for use through an API.

> Status: early. The layout below is the agreed starting point; directories fill
> in as each practice project lands.

## Repository layout

```
.
├── docs/
│   ├── learning/     # study notes on prompt engineering
│   ├── references/   # summaries of official vendor guides, with source links
│   └── specs/        # spec-driven development documents, one folder per project
├── experiments/      # tests, answer keys and experiment code that is not shipped, one folder per plugin
├── plugins/          # installable plugins (Claude Code plugin format)
├── prompts/          # standalone system prompts, with English/Korean variants
├── tools/            # shared tools used across projects (e.g. skill A/B comparison)
├── AGENTS.md         # working rules for coding agents in this repository
└── CLAUDE.md         # Claude Code entry point; imports AGENTS.md
```

Each directory has its own `README.md` that states what belongs there.

## Practice projects

| Project | Summary | Status |
|---|---|---|
| [hr-plugin](plugins/hr-plugin/) | Sorts employees by risk of leaving from a monthly HR workbook, and shows the result on a dashboard | In development |

## Using the plugins

Each plugin folder holds its own marketplace manifest, so the folder itself can be
added as a marketplace. See the plugin's README for the commands, for example
[plugins/hr-plugin](plugins/hr-plugin/README.md) (Korean).

## Language policy

Everything is written in English, except:

- Content that is intentionally Korean.
- Prompts kept in both languages to compare model performance. These use a
  language suffix: `name.en.md` and `name.ko.md`.

## Data policy

No real personal data is committed to this repository. Examples and fixtures are
synthetic. Data files (`*.xlsx`, `*.csv`, `data/`) are ignored by default; see
[`.gitignore`](.gitignore) and [SECURITY.md](SECURITY.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Work happens on feature branches and lands
on `main` through pull requests.

## License

[MIT](LICENSE)
