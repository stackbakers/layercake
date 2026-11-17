#!/bin/sh
set -eu
npm install -g @openai/codex@0.169.0 @anthropic-ai/claude-code@2.1.326 @fission-ai/openspec@2.0.0
case "${EXTRA_TOOLS:-}" in
  '') ;;
  opencode) npm install -g opencode-ai@1.19.5 ;;
  dsh) npm install -g @deepseek-ai/dsh@0.2.2-rc.1 ;;
  opencode,dsh) npm install -g opencode-ai@1.19.5 @deepseek-ai/dsh@0.2.2-rc.1 ;;
  *) echo 'Unknown EXTRA_TOOLS; choose opencode, dsh or opencode,dsh' >&2; exit 1 ;;
esac
