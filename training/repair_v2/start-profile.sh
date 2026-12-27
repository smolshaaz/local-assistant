#!/bin/zsh
# Opt-in runtime profile. No model weights, router files or saved settings are changed.
set -eu
ROOT=${0:A:h:h:h}
cd "$ROOT"
if [[ -e var/training/.lock ]]; then
  print -u2 'A training lock exists. Finish the model job before starting the assistant.'
  exit 1
fi
services/bonsai/.venv/bin/python - <<'PY'
import hashlib,json
from pathlib import Path
p=Path('training/repair_v2')
d=json.loads((p/'runtime-decision.json').read_text())
assert d['status']=='approved_for_local_trial','Runtime compatibility checks have not passed.'
for name,h in d['file_hashes'].items():
 assert hashlib.sha256((p/name).read_bytes()).hexdigest()==h,f'Profile changed after verification: {name}'
assert hashlib.sha256(Path('var/bonsai_tools.json').read_bytes()).hexdigest()==d['tool_schema_sha256'],'Tool schema changed; review compatibility before launch.'
PY
scripts/stop.sh bonsai || true
mkdir -p var/logs var/run
nohup services/bonsai/.venv/bin/python -u training/repair_v2/serve_profile.py > var/logs/bonsai-profile.log 2>&1 < /dev/null &
print -r -- $! > var/run/bonsai.pid
services/bonsai/.venv/bin/python - <<'PYWAIT'
import json,time,urllib.request
from pathlib import Path
token=Path('var/secrets/token').read_text().strip()
for attempt in range(60):
 try:
  request=urllib.request.Request('http://127.0.0.1:8712/profile',headers={'Authorization':'Bearer '+token})
  with urllib.request.urlopen(request,timeout=1) as response:
   assert json.load(response)['profile']=='repair-v2'
  break
 except Exception:
  time.sleep(.5)
else:raise SystemExit('Profile server did not become ready. See var/logs/bonsai-profile.log.')
PYWAIT
print 'Started the opt-in Qwen prompt profile. Log: var/logs/bonsai-profile.log' 
scripts/start.sh laya controller
print 'Open LocalAssistant normally. To undo: training/repair_v2/restore-default.sh'
