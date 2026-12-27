"""Offline text generation only. Never execute predicted calls."""
import argparse, collections, json, re, time
from pathlib import Path
from build import HERE, render

def parse(text):
    blocks=re.findall(r'<tool_call>\s*(.*?)\s*</tool_call>',text,re.S)
    calls=[]
    try:
        for b in blocks:
            c=json.loads(b)
            if set(c)!={'name','arguments'} or not isinstance(c['arguments'],dict): return None
            calls.append(c)
    except (ValueError,TypeError): return None
    if not blocks and (any(x in text for x in ['<tool_call','"arguments"','"tool_calls"']) or re.search(r'^\s*\{\s*"name"',text)): return None
    return calls

def score(rows):
    actions=[r for r in rows if r['expected_calls']]
    text=[r for r in rows if not r['expected_calls']]
    return {'action_exact':{'correct':sum(r['exact_call_match'] for r in actions),'total':len(actions)},
            'no_tool':{'correct':sum(r['no_tool_ok'] for r in text),'total':len(text)},
            'reply_exact_diagnostic_only':{'correct':sum(r['reply_exact'] for r in text),'total':len(text)},
            'note':'No-tool accuracy does not measure helpfulness, factuality or success claims. Review text replies manually. Oracle lanes supplied; no routing or real tool execution tested.'}

def main():
    p=argparse.ArgumentParser(); p.add_argument('--model',required=True); p.add_argument('--adapter'); p.add_argument('--out',required=True); a=p.parse_args()
    import mlx.core as mx
    from mlx_lm import load, generate
    from mlx_lm.sample_utils import make_sampler
    mx.set_cache_limit(128*2**20)
    model,tok=load(a.model,adapter_path=a.adapter,tokenizer_config={'local_files_only':True,'trust_remote_code':False})
    examples=[json.loads(l) for l in (HERE/'curriculum.jsonl').read_text().splitlines() if json.loads(l)['split']=='test']
    rows=[]; dest=Path(a.out); start=time.time()
    for i,e in enumerate(examples):
        row=render(e,target=False)
        tokens=tok.apply_chat_template(row['messages'],tools=row.get('tools'),add_generation_prompt=True)
        t=time.time(); got=generate(model,tok,prompt=tokens,max_tokens=192,sampler=make_sampler(temp=0),verbose=False)
        calls=parse(got)
        rows.append({'id':e['id'],'family':e['family'],'lane':e['lane'],'kind':e['kind'],'messages':row['messages'][1:], 'expected_calls':e['calls'],'expected_reply':e['reply'],'got':got,
                     'exact_call_match':bool(e['calls']) and calls==e['calls'],
                     'no_tool_ok':not e['calls'] and calls==[] and bool(got.strip()),
                     'reply_exact':not e['calls'] and got.strip()==e['reply'].strip(),'seconds':round(time.time()-t,2)})
        dest.write_text(json.dumps({'metrics':score(rows),'outputs':rows,'complete':False},ensure_ascii=False,indent=2))
        print(f'Evaluation {i+1}/{len(examples)}: {rows[-1]["seconds"]}s',flush=True); mx.clear_cache()
    report={'metrics':score(rows),'outputs':rows,'complete':True,'seconds':round(time.time()-start,2),'peak_gb':round(mx.get_peak_memory()/2**30,3)}
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)); print(json.dumps(report['metrics']),flush=True)
if __name__=='__main__': main()
