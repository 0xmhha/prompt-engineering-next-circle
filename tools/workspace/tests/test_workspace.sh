#!/usr/bin/env bash
# Tests for workspace.sh. Each case copies the script into a throwaway git repository.
set -uo pipefail

readonly SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)/workspace.sh"
failures=0

setup() {
  sandbox=$(cd "$(mktemp -d)" && pwd -P)
  repo="$sandbox/repo"
  mkdir -p "$repo/tools/workspace" "$repo/plugins/p"
  git -C "$repo" init -q
  cp "$SCRIPT" "$repo/tools/workspace/workspace.sh"
}

teardown() { rm -rf "${sandbox:?}"; }

expect() {
  local name=$1 want_code=$2 want_out=$3; shift 3
  local out code
  out=$("$@" 2>&1); code=$?
  if [[ "$code" != "$want_code" || "$out" != *"$want_out"* ]]; then
    echo "FAIL $name: exit $code, output: $out"
    failures=$((failures + 1))
  else
    echo "ok   $name"
  fi
}

setup
ws="$repo/tools/workspace/workspace.sh"
expect "path from repo root" 0 "$sandbox/.workspace/hr-plugin/make-dashboard" "$ws" hr-plugin make-dashboard
expect "same path from a subfolder" 0 "$sandbox/.workspace/hr-plugin/make-dashboard" bash -c "cd '$repo/plugins/p' && '$ws' hr-plugin make-dashboard"
expect "subfolder" 0 "$sandbox/.workspace/hr-plugin/x/ab/run-1" "$ws" hr-plugin x ab/run-1
[[ -d "$sandbox/.workspace/hr-plugin/x/ab/run-1" ]] && echo "ok   folder created" || { echo "FAIL folder created"; failures=$((failures + 1)); }
expect "missing argument" 2 "usage" "$ws" hr-plugin
expect "slash in skill" 2 "must not contain '/'" "$ws" hr-plugin a/b
expect "dot-dot in subfolder" 2 "must not contain '..'" "$ws" hr-plugin x ../../etc
expect "absolute subfolder" 2 "must be relative" "$ws" hr-plugin x /tmp
mkdir -p "$sandbox/.claude-plugin" && touch "$sandbox/.claude-plugin/plugin.json"
expect "plugin above the workspace" 2 "plugin.json" "$ws" hr-plugin x
teardown

setup
mv "$repo/tools" "$sandbox/tools" && rm -rf "$repo"
expect "outside a git repository" 2 "not inside a git repository" "$sandbox/tools/workspace/workspace.sh" hr-plugin x
teardown

[[ $failures -eq 0 ]] && echo "all passed" || { echo "$failures failed"; exit 1; }
