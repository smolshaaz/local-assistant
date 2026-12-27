import sys,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
from probe import judge,parse,clean
cases={e['id']:e for e in map(json.loads,(HERE/'development.jsonl').read_text().splitlines())}
files={'base':ROOT/'var/training/offline-pack-v1/20260927-134959/before.json','v1':ROOT/'var/training/offline-pack-v1/20260927-134959/after.json','alpha02':ROOT/'var/training/repair-v2/alpha02.json','context_base':ROOT/'var/training/repair-v2/context-base.json'}
report={}
for name,p in files.items():
 if not p.exists():continue
 data=json.loads(p.read_text());rows=[]
 for o in data['outputs']:
  e=cases[o['id']];s=clean(o['got']);rows.append({'id':e['id'],'action':bool(e['calls']),'ok':judge(e,o['got']),'no_tool':parse(s)==[] and bool(s)})
 action=[x for x in rows if x['action']];text=[x for x in rows if not x['action']]
 report[name]={'complete':data['complete'],'action':[sum(r['ok'] for r in action),len(action)],'text_semantic':[sum(r['ok'] for r in text),len(text)],'no_tool':[sum(r['no_tool'] for r in text),len(text)]}
print(json.dumps(report,indent=2))
(ROOT/'var/training/repair-v2/development-summary.json').write_text(json.dumps(report,indent=2))
