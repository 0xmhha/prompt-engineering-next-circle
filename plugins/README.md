# plugins

Installable plugins in the Claude Code plugin format. One directory per plugin:

```
plugins/<plugin-name>/
├── .claude-plugin/plugin.json
├── skills/<skill-name>/SKILL.md
├── commands/          # optional
├── agents/            # optional
└── README.md
```

A plugin is copied into Claude Code's cache on install, so it must be
self-contained: no references to files outside its own directory.

A marketplace manifest (`.claude-plugin/marketplace.json` at the repository
root) is added with the first released plugin.
