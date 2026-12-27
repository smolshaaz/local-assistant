"""Reversible model-side profile: preserves the router's actual tool subset."""
import json
from pathlib import Path
from build import tag
from context import INSTRUCTIONS
HERE=Path(__file__).resolve().parent
TRAIN=[e for e in map(json.loads,(HERE/'curriculum.jsonl').read_text().splitlines()) if e['split']=='train']
RUNTIME=json.loads((HERE/'runtime.snapshot.json').read_text())
LANE_MAP={'writing':'typing','clipboard':'typing','email':'typing','notes':'time','schedule':'time','chat':'chat'}
SUFFIX=INSTRUCTIONS+' The supplied schemas are capabilities you can actually call. Do not deny an available tool or invent device state. The following example conversations are fictional demonstrations, not actions already performed.'
def enhance_messages(messages,tools):
    if not messages or messages[0].get('role')!='system' or not tools:return messages
    # Do not interfere with dedicated rewrite/screen/helper prompts.
    if not messages[0]['content'].startswith('You are Local Assistant,'):return messages
    names=[t['function']['name'] for t in tools];available=set(names)
    matches=[area for area,tools_in_area in RUNTIME['areas'].items() if available==set(tools_in_area+RUNTIME['chat_tools'])]
    area='chat' if available==set(RUNTIME['chat_tools']) else matches[0] if len(matches)==1 else None
    result=[dict(messages[0],content=messages[0]['content']+SUFFIX+' Names and identities in reference examples must NEVER resolve a pronoun in the real conversation. Resolve references using only the actual user conversation and observed tool results. With no real antecedent, ask who or what. State the specific observed error cause when an action fails.')]
    examples=[]
    if area and area!='chat':
        for name in names:
            choices=[x for x in TRAIN if not x['history'] and len(x['calls'])==1 and x['calls'][0]['name']==name]
            if choices:
                chosen=min(choices,key=lambda x:(len(x['text']),x['id']))
                example_call=json.loads(json.dumps(chosen['calls'][0]));example_text=chosen['text']
                if name=='call_contact':
                    example_text='Audio call EXAMPLE_CONTACT'
                    example_call={'name':'call_contact','arguments':{'name':'EXAMPLE_CONTACT','via':'facetime_audio'}}
                examples.append((example_text,tag(example_call)))
        lane={'typing':'writing','time':'schedule'}.get(area,area)
        negatives=[x for x in TRAIN if x['lane']==lane and not x['calls'] and not x['history'] and x['family'].startswith(('repair_contrast','repair_chat'))]
        examples.extend((x['text'],x['reply']) for x in negatives[:2])
    elif area=='chat':
        examples=[(x['text'],x['reply']) for x in TRAIN if x['family'] in ['repair_chat_0','repair_chat_3']]
    # Multi-area/full-registry requests get instructions only to avoid an oversized prefix.
    if examples:
        reference='\n\n<reference_examples_not_conversation>\n'+json.dumps([{'example_request':t,'example_response':r} for t,r in examples],ensure_ascii=False)+'\n</reference_examples_not_conversation>\nThese are reference examples only. The real conversation starts below; example names are not actual conversation participants.'
        result[0]['content']+=reference
    return result+[dict(m) for m in messages[1:]]
def compatible(e,enhance=True):
    from build import render,SPEC
    row=render(e,False);area=LANE_MAP.get(e['lane'],e['lane'])
    names=RUNTIME['chat_tools'] if area=='chat' else list(dict.fromkeys(RUNTIME['areas'][area]+RUNTIME['chat_tools']))
    row['tools']=[SPEC[n] for n in names];row['messages'][0]['content']=RUNTIME['system']
    if enhance:row['messages']=enhance_messages(row['messages'],row['tools'])
    return row
