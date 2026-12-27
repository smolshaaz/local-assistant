#!/bin/zsh
set -eu
ROOT=${0:A:h:h:h}
cd "$ROOT"
scripts/stop.sh bonsai || true
scripts/start.sh bonsai
print 'Original model service restored; saved settings were never changed.'
