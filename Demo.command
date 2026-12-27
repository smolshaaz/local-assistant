#!/bin/zsh
set -eu
cd "${0:A:h}/controller"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 24 ? 0 : 1)' 2>/dev/null; then
  echo "This demo needs Node.js 24 or newer."
  exit 1
fi
if [[ ! -d node_modules/zod ]]; then
  npm ci --ignore-scripts --no-audit --no-fund
fi
exec node src/demo.ts "$@"
