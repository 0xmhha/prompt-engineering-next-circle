#!/usr/bin/env bash
# Print the development workspace folder for one skill, creating it first.
#
#   tools/workspace/workspace.sh <plugin> <skill> [subfolder]
#
# The folder is <parent of the repository root>/.workspace/<plugin>/<skill>[/<subfolder>].
# The repository root comes from git, found from this script's own location, so the
# result is the same whatever the current folder is and on any machine.
#
# Exit codes: 0 printed the absolute path; 2 bad argument, not in a git repository,
# or a folder above the workspace holds .claude-plugin/plugin.json.
set -euo pipefail

readonly WORKSPACE_DIR=".workspace"
readonly PLUGIN_MARKER=".claude-plugin/plugin.json"
readonly EXIT_REJECTED=2

reject() {
  echo "workspace.sh: $*" >&2
  exit "$EXIT_REJECTED"
}

check_name() {
  local label=$1 value=$2
  [[ -n "$value" ]] || reject "$label is empty"
  [[ "$value" != */* ]] || reject "$label must not contain '/': $value"
  [[ "$value" != "." && "$value" != ".." ]] || reject "$label must not be '$value'"
}

check_subfolder() {
  local value=$1 part
  [[ "$value" != /* ]] || reject "subfolder must be relative: $value"
  IFS=/ read -r -a parts <<< "$value"
  for part in "${parts[@]}"; do
    [[ "$part" != ".." ]] || reject "subfolder must not contain '..': $value"
  done
}

# Installing a plugin copies its whole folder, so a workspace must never sit inside one.
check_no_plugin_above() {
  local dir=$1
  while :; do
    [[ ! -f "$dir/$PLUGIN_MARKER" ]] || reject "$dir holds $PLUGIN_MARKER; a workspace below it would be copied on install"
    [[ "$dir" != "/" ]] || return 0
    dir=$(dirname "$dir")
  done
}

main() {
  [[ $# -eq 2 || $# -eq 3 ]] || reject "usage: workspace.sh <plugin> <skill> [subfolder]"
  local plugin=$1 skill=$2 sub=${3:-}
  check_name plugin "$plugin"
  check_name skill "$skill"
  [[ -z "$sub" ]] || check_subfolder "$sub"

  local here root
  here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
  root=$(git -C "$here" rev-parse --show-toplevel 2>/dev/null) || reject "not inside a git repository: $here"

  local base target
  base="$(dirname "$root")/$WORKSPACE_DIR"
  target="$base/$plugin/$skill${sub:+/$sub}"
  check_no_plugin_above "$(dirname "$root")"

  mkdir -p "$target"
  (cd "$target" && pwd -P)
}

main "$@"
