"""Compare two reports by paired case IDs; never activate a candidate."""
import argparse,json
from pathlib import Path
from probe import judge,parse,clean
p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',required=True);a=p.parse_args()
b=json.loads(Path(a.base).read_text());c=json.loads(Path(a.candidate).read_text())
assert b['complete'] and c['complete']
base={e['id']:e for e in b['outputs']};cand={e['id']:e for e in c['outputs']}
assert set(base)==set(cand)
summary={};regressions=[];gains=[]
for name,data in [('base',base),('candidate',cand)]:
 actions=[e for e in data.values() if e['calls']];texts=[e for e in data.values() if not e['calls']]
 summary[name]={'action_exact':[sum(judge(e,e['got']) for e in actions),len(actions)],'text_behavior':[sum(judge(e,e['got']) for e in texts),len(texts)],'no_tool':[sum(parse(clean(e['got']))==[] and bool(clean(e['got'])) for e in texts),len(texts)]}
for key,e in base.items():
 before=judge(e,e['got']);after=judge(cand[key],cand[key]['got'])
 if before!=after:
  item={'id':key,'text':e['text'],'history':e['history'],'calls':e['calls'],'expected_reply':e['reply'],'before':e['got'],'after':cand[key]['got']}
  (gains if after else regressions).append(item)
summary.update(gains=gains,regressions=regressions,decision='review_required_not_activated',limits='Small authored oracle-lane probes; no real actions, router, audio or GUI behavior tested.')
Path(a.out).write_text(json.dumps(summary,indent=2,ensure_ascii=False))
print(json.dumps({k:v for k,v in summary.items() if k not in ['gains','regressions']},indent=2))
