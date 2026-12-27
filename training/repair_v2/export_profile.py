"""Export an explicit, reviewable prompt profile; does not install it."""
import argparse,hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'training/offline_pack_v1'))
from build import LANES
p=argparse.ArgumentParser();p.add_argument('--complete-context',action='store_true');p.add_argument('--out',required=True);a=p.parse_args()
if a.complete_context:
 from context_complete import contextual
else:
 from context import contextual
lanes={}
for lane in LANES:
 row=contextual({'lane':lane,'text':'USER_REQUEST_PLACEHOLDER','history':[],'calls':[],'reply':''})
 lanes[lane]={'prefix_messages':row['messages'][:-1],'tools':row.get('tools',[])}
profile={'format':'local-assistant-prompt-profile-v1','model':'qwen3-4b-instruct-2507-4bit','adapter':None,'status':'not_installed','schema_sha256':hashlib.sha256((ROOT/'training/offline_pack_v1/tools.snapshot.json').read_bytes()).hexdigest(),'notes':'These are oracle curriculum lanes. Runtime router tool groups differ; integrate and test explicitly. Never execute demonstration calls. Append actual conversation after prefix_messages. Filter examples to tools supplied at runtime.','lanes':lanes}
Path(a.out).write_text(json.dumps(profile,indent=2,ensure_ascii=False))
