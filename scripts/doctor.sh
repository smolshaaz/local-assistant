#!/bin/zsh
# Read-only health report: hardware, toolchains, disk, memory, models, services. Prints no secrets.
ROOT=${0:A:h:h}; cd "$ROOT"
echo "== machine"; echo "$(sysctl -n hw.model) $(uname -m), macOS $(sw_vers -productVersion), RAM $(( $(sysctl -n hw.memsize) / 1073741824 )) GB"
echo "disk free: $(df -h ~ | tail -1 | awk '{print $4}')   $(sysctl -n vm.swapusage)"
memory_pressure | tail -1
echo "== toolchains"
echo "uv $(uv --version 2>/dev/null | cut -d' ' -f2)  node $(node --version)  $(swift --version 2>/dev/null | head -1 | sed 's/.*Swift version \([0-9.]*\).*/swift \1/')  $(xcodebuild -version 2>/dev/null | head -1)"
for s in laya bonsai; do printf "%-7s venv: " $s; services/$s/.venv/bin/python -c "import mlx.core as m, importlib.metadata as md; print('mlx', m.__version__, '| laya-mlx' if '$s'=='laya' else '| mlx-lm', md.version('laya-mlx' if '$s'=='laya' else 'mlx-lm'))" 2>/dev/null || echo MISSING; done
[[ -x mac/build/LocalAssistant.app/Contents/MacOS/LocalAssistant ]] && echo "mac helper: built" || echo "mac helper: not built (scripts/build-mac.sh)"
echo "== models"; python3 scripts/verify_models.py | grep -v '^ok' || true; python3 scripts/verify_models.py >/dev/null && echo "all pinned model files verified"
echo "== services"
T="Authorization: Bearer $(cat var/secrets/token 2>/dev/null)"
for p in 8711:laya 8712:bonsai 8710:controller; do
  port=${p%%:*}; name=${p##*:}
  ep=/health; [[ $name == controller ]] && ep=/v1/health
  r=$(curl -s -m 3 -H "$T" 127.0.0.1:$port$ep) && echo "$name: up $(echo $r | python3 -c 'import json,sys;d=json.load(sys.stdin);print({k:d[k] for k in d if k in ("active_mb","load_s","adapter","apps","early_execution")})')" || echo "$name: down"
done
