# HR Insight — Decision Log

Decisions for the HR Insight plugin, made one at a time in conversation.
Later spec documents cite these IDs instead of restating them.

| ID | Topic | Status |
|---|---|---|
| D1 | Audience and unit of output (individual vs. organization) | Decided |
| D2 | Prediction target (horizon, exit types) | Open |
| D3 | Privacy and ethics boundary (columns used, what is forbidden) | Open |
| D4 | Analysis method (rule scoring, statistical model, hybrid) | Open |
| D5 | Input data contract (fixed workbook schema vs. generic mapping) | Open |
| D6 | Execution structure and packaging (where computation runs, shared tools, other agents) | Open |
| D7 | Dashboard form and filters | Open |
| D8 | Verification and definition of done | Open |
| D9 | HR domain research (scope and record) | In progress |
| D10 | Division of work between LLM and code tools | Decided |

Order: D9 runs first, because its findings ground D2–D5.

---

## D1. Audience and unit of output

**Decided: two layers.** The organization view is the default. An individual
view is for HR users only, and shows each person's risk drivers together with
suggested supportive actions.

**Realization (user direction):** a local generator tool composes feature blocks
into a single self-contained HTML file. Better alternatives may be proposed.

**Options not chosen**

- Organization only — fails the stated goal of finding at-risk employees; teams of
  7–9 people make aggregates nearly individual anyway.
- Individual list first — fastest to build, but a bare score list invites misuse.

**Known limitation:** a local HTML file cannot enforce access control. Separation
of the two layers must come from how files are generated and handled.

---

## D10. Division of work between LLM and code tools

**Decided (user principle):** decisions that need judgment are made by the LLM
through explicit skill prompts. Anything that can be done deterministically is a
code-level tool, and the skill calls the tool to process data. The goal is token
efficiency.

Implications for later topics:

- Data loading, cleaning, as-of cut-off, feature computation, scoring, small-group
  suppression and HTML generation are tool candidates.
- Interpreting drivers, choosing actions, and writing narrative summaries are LLM
  candidates.
- Personal data should reach the LLM only after masking or aggregation (see D3).

---

## D9. HR domain research

**Purpose (user):** the research exists to make D1–D5 decidable, and to find the
capabilities the skills need.

**Scope in progress:**

1. Turnover prediction research — predictors, methods for small samples, validation.
2. HR practice — how teams act on risk, cost of turnover, standard metrics and views.
3. Legal and ethics — Korean PIPA (incl. automated decisions), EU AI Act, fairness,
   small-group disclosure, survey confidentiality.

Findings: [`research/README.md`](research/README.md) (synthesis) and three
reports in `research/`. Key claims are pending independent verification.
