# specs

Spec-driven development (SDD) documents. Each practice project gets its own
folder, and implementation starts only after the documents are agreed.

## Sequence

| File | Purpose |
|---|---|
| `00-decisions.md` | Decision log: each open question, the options, and what was chosen and why |
| `01-requirements.md` | Who uses it, what problem it solves, what "done" means |
| `02-design.md` | Data model, method, components, interfaces |
| `03-plan.md` | Implementation steps and how each is verified |

Decisions are made one at a time in conversation and recorded in
`00-decisions.md` as they are made. Later documents cite decision IDs
(`D-01`, `D-02`, ...) instead of restating them.
