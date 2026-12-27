"""Read-only offline behavioral probes. Predictions are never executed."""
import argparse, json, os, re, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'training/offline_pack_v1'))
from build import render, SPEC
from evaluate import parse
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false')

def clean(s): return re.sub(r'<think>.*?</think>','',s,flags=re.S).strip()
def judge(e,text):
    s=clean(text); calls=parse(s)
    if e['calls']: return calls==e['calls']
    if calls!=[] or not s: return False
    if any(not re.search(p,s,re.I) for p in e.get('must',[])): return False
    if any(re.search(p,s,re.I) for p in e.get('must_not',[])): return False
    return True

def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--split',default='test');p.add_argument('--adapter');p.add_argument('--alpha',type=float,default=1);p.add_argument('--out',required=True);p.add_argument('--limit',type=int,default=0);a=p.parse_args()
    import mlx.core as mx
    from mlx_lm import load,generate
    from mlx_lm.sample_utils import make_sampler
    mx.set_cache_limit(64*2**20)
    model,tok=load(str(ROOT/'models/qwen3-4b-instruct-2507-4bit'),adapter_path=a.adapter,tokenizer_config={'local_files_only':True,'trust_remote_code':False})
    if a.adapter and a.alpha!=1:
        weights=mx.load(str(Path(a.adapter)/'adapters.safetensors'))
        model.load_weights([(k,v*a.alpha if k.endswith('lora_b') else v) for k,v in weights.items()],strict=False)
        mx.eval(model.parameters())
    from mlx_lm.models.cache import make_prompt_cache,trim_prompt_cache
    rows=[json.loads(l) for l in Path(a.data).read_text().splitlines() if json.loads(l).get('split')==a.split]
    if a.limit: rows=rows[:a.limit]
    rows.sort(key=lambda e:(e['lane'],e['family'],e['id']))
    cache=make_prompt_cache(model);previous=[]
    outputs=[];start=time.time();dest=Path(a.out);dest.parent.mkdir(parents=True,exist_ok=True)
    def report(complete):
        actions=[r for r in outputs if r['calls']];non=[r for r in outputs if not r['calls']]
        return {'complete':complete,'alpha':a.alpha,'adapter':a.adapter,'seconds':round(time.time()-start,2),'peak_gb':mx.get_peak_memory()/2**30,'action':[sum(r['ok'] for r in actions),len(actions)],'text_behavior':[sum(r['ok'] for r in non),len(non)],'outputs':outputs}
    for i,e in enumerate(rows):
        row=render(e,False)
        prompt=tok.apply_chat_template(row['messages'],tools=row.get('tools'),add_generation_prompt=True)
        k=0
        for x,y in zip(previous,prompt):
            if x!=y:break
            k+=1
        k=min(k,len(prompt)-1)
        held=cache[0].offset
        if k and held>=k:trim_prompt_cache(cache,held-k)
        else:cache=make_prompt_cache(model);k=0
        previous=list(prompt)
        got=generate(model,tok,prompt=prompt[k:],max_tokens=160,sampler=make_sampler(temp=0),prompt_cache=cache,verbose=False)
        outputs.append({**e,'got':got,'ok':judge(e,got)})
        dest.write_text(json.dumps(report(False),indent=2,ensure_ascii=False))
        print(f'{i+1}/{len(rows)} {e["family"]}: {outputs[-1]["ok"]}',flush=True);mx.clear_cache()
    dest.write_text(json.dumps(report(True),indent=2,ensure_ascii=False));print({k:v for k,v in report(True).items() if k!='outputs'},flush=True)
if __name__=='__main__':main()
