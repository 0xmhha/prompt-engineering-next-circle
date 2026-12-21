# plugins

Installable plugins in the Claude Code plugin format. One directory per plugin:

```
plugins/<plugin-name>/
├── .claude-plugin/plugin.json        # lists the skill folders under "skills"
├── <skill-name>/SKILL.md
├── commands/          # optional
├── agents/            # optional
└── README.md
```

The marketplace manifest is not kept here. All plugins are listed in the
repository's `.claude-plugin/marketplace.json` (marketplace `0xmhha-hrteam`).
To add a plugin, add an entry there with `"source": "./plugins/<plugin-name>"`.
Leave `version` and `description` out of the entry so `plugin.json` stays the
only place that sets them.

A plugin is copied into Claude Code's cache on install, so it must be
self-contained: no references to files outside its own directory.

Tests and experiment code stay in `experiments/<plugin-name>/<skill-name>/`.
