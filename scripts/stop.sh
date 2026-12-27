#!/bin/zsh
# Stop local services. Usage: scripts/stop.sh [name ...]
ROOT=${0:A:h:h}; cd "$ROOT"
for s in ${@:-controller bonsai laya}; do
  pidf=var/run/$s.pid
  if [[ -f $pidf ]] && kill -0 $(<$pidf) 2>/dev/null; then kill $(<$pidf) && echo "stopped $s"; fi
  rm -f $pidf
  # fallback: stale pid file -> stop whatever still listens on the service port
  port=${${(M)s:#laya}:+8711}; port=${port:-${${(M)s:#bonsai}:+8712}}; port=${port:-8710}
  pid=$(lsof -ti tcp:$port -sTCP:LISTEN 2>/dev/null); [[ -n $pid ]] && kill $pid && echo "stopped $s (port $port)"
done
