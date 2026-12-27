#!/bin/zsh
# Reproducible, unprivileged setup. Never downloads model weights (they are placed manually in models/).
# Needs: uv, node >= 24, Xcode command line tools (swift). Usage: scripts/bootstrap.sh
set -eu
ROOT=${0:A:h:h}; cd "$ROOT"
echo "== model files"; python3 scripts/verify_models.py
echo "== laya venv (laya-mlx)";   (cd services/laya && uv sync --frozen --python 3.12 -q)
echo "== bonsai venv (mlx-lm)";   (cd services/bonsai && uv sync --frozen --python 3.12 -q)
echo "== controller deps";        (cd controller && npm ci --no-fund --no-audit --silent)
echo "== mac helper";             scripts/build-mac.sh
mkdir -p var/secrets && chmod 700 var/secrets
[[ -f var/secrets/token ]] || (umask 077 && python3 -c "import secrets;print(secrets.token_urlsafe(32))" > var/secrets/token)
echo "bootstrap complete. Next: scripts/start.sh && open mac/build/LocalAssistant.app"
