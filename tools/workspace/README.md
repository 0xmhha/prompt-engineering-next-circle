# workspace

Prints the development workspace folder for one skill, creating it first.

```bash
tools/workspace/workspace.sh <plugin> <skill> [subfolder]
# /…/<parent of the repository>/.workspace/<plugin>/<skill>[/<subfolder>]
```

## What it does

- Finds the repository root with git, starting from the script's own folder. The
  path is the same from any current folder and on any machine.
- Builds `<parent of the repository root>/.workspace/<plugin>/<skill>[/<subfolder>]`,
  outside the repository (hr-plugin `DECISIONS.md`, "Output locations"), creates it, and prints its
  absolute path on stdout.
- Exits 2, creating nothing, when an argument is empty or holds `/` (plugin, skill),
  `..`, or a leading `/` (subfolder); when the script is not in a git repository; or
  when a folder above the workspace holds `.claude-plugin/plugin.json`, because
  installing that plugin would copy the workspace too.

It does not decide who calls it or when, and it never deletes anything.

## Install and run

Nothing to install: bash and git. Use the printed path directly, for example
`--out "$(tools/workspace/workspace.sh hr-plugin analyze-hr-attrition-risk)"`.

## Network

None.

## Tests

```bash
tools/workspace/tests/test_workspace.sh
```

Each case copies the script into a throwaway git repository under the system temp folder.
