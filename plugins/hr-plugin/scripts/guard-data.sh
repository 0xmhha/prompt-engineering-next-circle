#!/bin/bash
# PreToolUse hook for Bash. It runs on every Bash call in every session where
# hr-plugin is enabled, so the common case must stay cheap: bash builtins decide
# whether the call needs a closer look, and only then is Python started.
#
# A closer look is needed when
#   - an hr-plugin subagent makes the call (it must not open the source workbook
#     or the hr-risk-private folder), or
#   - the command mentions both git and .xlsx (data workbooks are not committed).
INPUT=$(cat)
case "$INPUT" in
  *'"agent_type"'*'"hr-plugin:'*) ;;
  *git*.xlsx*) ;;
  *) exit 0 ;;
esac
printf '%s' "$INPUT" | exec python3 -I "$(dirname "$0")/guard_data.py"
