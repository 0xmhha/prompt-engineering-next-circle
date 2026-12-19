# plugins

Installable plugins in the Claude Code plugin format. One directory per plugin:

```
plugins/<plugin-name>/
├── .claude-plugin/plugin.json        # lists the skill folders under "skills"
├── .claude-plugin/marketplace.json   # lets this folder be added as a marketplace
├── <skill-name>/SKILL.md
├── commands/          # optional
├── agents/            # optional
└── README.md
```

A plugin is copied into Claude Code's cache on install, so it must be
self-contained: no references to files outside its own directory.

Tests and experiment code stay in `experiments/<plugin-name>/<skill-name>/`.
