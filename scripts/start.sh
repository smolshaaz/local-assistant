#!/bin/zsh
# Start local services in the background. Usage: scripts/start.sh [laya|bonsai|controller ...]
set -eu
ROOT=${0:A:h:h}; cd "$ROOT"
mkdir -p var/logs var/run
start() {
  local name=$1; shift
  local pidf=$ROOT/var/run/$name.pid
  if [[ -f $pidf ]] && kill -0 $(<$pidf) 2>/dev/null; then echo "$name already running (pid $(<$pidf))"; return; fi
  nohup "$@" >>$ROOT/var/logs/$name.log 2>&1 &
  echo $! > $pidf; echo "started $name (pid $!)"
}
if (( $# )); then services=($@); else services=(laya bonsai controller); fi
for s in $services; do
  case $s in
    laya)       # promoted local fine-tune if present; roll back with LAYA_MODEL=$ROOT/models/laya
                lm=${LAYA_MODEL:-$ROOT/models/laya-local-v1}; [[ -d $lm ]] || lm=$ROOT/models/laya
                (cd services/laya && LAYA_MODEL=$lm start laya .venv/bin/python -W ignore server.py) ;;
    bonsai)     (cd services/bonsai && start bonsai .venv/bin/python server.py) ;;
    controller) (cd controller && start controller node src/server.ts) ;;
    *) echo "unknown service $s"; exit 1 ;;
  esac
done
