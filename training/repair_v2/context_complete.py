"""Fixed, training-only capability examples; no test-query retrieval or gold labels."""
import json
from pathlib import Path
from build import render,tag,LANES
from context import INSTRUCTIONS,DEMO
HERE=Path(__file__).resolve().parent
TRAIN=[e for e in map(json.loads,(HERE/'curriculum.jsonl').read_text().splitlines()) if e['split']=='train']
def contextual(e):
    row=render(e,False);row['messages'][0]['content']+=INSTRUCTIONS+' The supplied schemas are capabilities you can actually call. Do not deny an available tool. You do not know whether an app is running or a file exists until an observation says so. The example conversations below are fictional demonstrations, not actions already performed or memories about this Mac.'
    examples=[]
    for text,answer in DEMO[e['lane']]:
        if isinstance(answer,str):examples.append((text,answer))
    # One short single-turn positive for each registered tool in this lane, if available.
    for name in LANES[e['lane']]:
        options=[x for x in TRAIN if not x['history'] and len(x['calls'])==1 and x['calls'][0]['name']==name]
        if options:
            chosen=min(options,key=lambda x:(len(x['text']),x['id']))
            examples.append((chosen['text'],tag(chosen['calls'][0])))
    # A second no-action example balances the capability examples.
    negatives=[x for x in TRAIN if x['lane']==e['lane'] and not x['calls'] and not x['history'] and x['family'].startswith('repair_contrast')]
    if negatives:
        chosen=max(negatives,key=lambda x:len(x['text']))
        examples.append((chosen['text'],chosen['reply']))
    messages=[]
    for text,answer in examples:messages.extend([{'role':'user','content':text},{'role':'assistant','content':answer}])
    row['messages'][1:1]=messages
    return row
