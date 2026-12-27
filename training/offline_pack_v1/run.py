"""Offline, isolated candidate training. Never promotes or restarts the assistant."""
import argparse, atexit, hashlib, json, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
MODEL=ROOT/'models/qwen3-4b-instruct-2507-4bit'
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_DATASETS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',WANDB_DISABLED='true',PYTHONUNBUFFERED='1',TOKENIZERS_PARALLELISM='false')

def preflight():
    from build import LANES, validate_call, render
    from transformers import AutoTokenizer
    from mlx_lm.tuner.datasets import ChatDataset
    import mlx_lm
    assert mlx_lm.__version__=='0.31.3',f'Review changed mlx-lm version: {mlx_lm.__version__}'
    assert (MODEL/'model.safetensors').is_file(),'Local Qwen weights missing; no download attempted.'
    assert shutil.disk_usage(ROOT).free > 4*2**30,'Need at least 4 GB free disk space.'
    manifest=json.loads((HERE/'manifest.json').read_text())
    for name,digest in manifest['file_hashes'].items():
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==digest,f'Dataset changed: {name}. Rebuild deliberately before training.'
    tok=AutoTokenizer.from_pretrained(str(MODEL),local_files_only=True,trust_remote_code=False)
    examples=[json.loads(l) for l in (HERE/'curriculum.jsonl').read_text().splitlines()]
    seen={}; lengths=[]
    for e in examples:
        assert e['family'] not in seen or seen[e['family']]==e['split'],'Family crosses splits'
        seen[e['family']]=e['split']
        for c in e['calls']: validate_call(c,e['lane'])
        row=render(e); ids,offset=ChatDataset([row],tok,mask_prompt=True).process(row)
        assert 0 < offset < len(ids),e['id']
        assert len(ids)<=1024, f'{e["id"]}: {len(ids)} tokens exceeds 1024; no silent truncation allowed'
        lengths.append(len(ids))
    # Ensure train files are exact rendered versions, not a stale export.
    for split in ['train','valid','test']:
        actual=[json.loads(l) for l in (HERE/'data'/f'{split}.jsonl').read_text().splitlines()]
        expected=[render(e) for e in examples if e['split']==split]
        assert sorted(map(lambda x:json.dumps(x,sort_keys=True),actual))==sorted(map(lambda x:json.dumps(x,sort_keys=True),expected))
    info={'mlx_lm':mlx_lm.__version__,'examples':len(examples),'max_tokens':max(lengths),'mean_tokens':round(sum(lengths)/len(lengths)), 'model':str(MODEL),'schema_matches_live_snapshot':(ROOT/'var/bonsai_tools.json').read_bytes()==(HERE/'tools.snapshot.json').read_bytes()}
    print(json.dumps(info,indent=2),flush=True)
    return info

def swap():
    s=subprocess.check_output(['/usr/sbin/sysctl','-n','vm.swapusage'],text=True)
    return float(re.search(r'used = ([\d.]+)M',s)[1])

def active_services():
    for port in (8710,8711,8712):
        p=subprocess.run(['/usr/sbin/lsof','-t',f'-iTCP:{port}','-sTCP:LISTEN'],capture_output=True,text=True)
        if p.stdout.strip(): return True
    return False

CHILD=None

def stop_child():
    global CHILD
    if CHILD and CHILD.poll() is None:
        os.killpg(CHILD.pid,signal.SIGTERM)
        try: CHILD.wait(timeout=10)
        except subprocess.TimeoutExpired: os.killpg(CHILD.pid,signal.SIGKILL); CHILD.wait()

def guard(cmd,log,swap_limit,timeout):
    global CHILD
    base=swap(); start=time.time()
    with log.open('w') as out:
        print('Stage log:',log,flush=True)
        CHILD=subprocess.Popen(cmd,cwd=ROOT,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            while CHILD.poll() is None:
                time.sleep(5)
                if swap()-base>swap_limit: raise RuntimeError(f'Swap grew more than {swap_limit} MB; stage stopped.')
                if time.time()-start>timeout: raise RuntimeError('Stage time limit exceeded.')
                if active_services(): raise RuntimeError('Assistant services restarted during training; stopping training to avoid memory contention.')
            if CHILD.returncode: raise RuntimeError(f'Stage exited {CHILD.returncode}. See {log}')
        finally: stop_child()


def main():
    p=argparse.ArgumentParser(); p.add_argument('--check',action='store_true'); p.add_argument('--iters',type=int,default=0); p.add_argument('--continue-from',type=Path); p.add_argument('--smoke',action='store_true'); p.add_argument('--swap-limit-mb',type=int,default=1536); p.add_argument('--stage-hours',type=float,default=8); a=p.parse_args()
    info=preflight()
    if a.check: return
    if active_services(): raise SystemExit('Close the LocalAssistant app and stop its services first: scripts/stop.sh')
    if a.iters<0 or a.swap_limit_mb<=0 or a.stage_hours<=0: raise SystemExit('Invalid limits')
    previous=None
    if a.continue_from:
        previous=a.continue_from.resolve()
        for name in ['curriculum.jsonl','tools.snapshot.json','data/train.jsonl','data/valid.jsonl','data/test.jsonl','evaluate.py']:
            if (previous/'package'/name).read_bytes() != (HERE/name).read_bytes():
                raise SystemExit(f'Cannot reuse run: changed {name}')
        old=json.loads((previous/'adapter/adapter_config.json').read_text())
        if Path(old['model']).resolve()!=MODEL.resolve() or old['num_layers']!=4 or old['lora_parameters']['rank']!=8:
            raise SystemExit('Checkpoint model or adapter configuration differs.')
        if not json.loads((previous/'before.json').read_text()).get('complete'):
            raise SystemExit('Previous baseline is incomplete.')
        if not (previous/'adapter/best.safetensors').is_file(): raise SystemExit('Saved best weights missing.')
    if a.smoke and not previous: raise SystemExit('--smoke requires --continue-from')
    lock=ROOT/'var/training/.lock' ; lock.parent.mkdir(parents=True,exist_ok=True)
    try: fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError: raise SystemExit(f'Training lock already exists: {lock}. Do not run alongside another training. Check its PID before removing a stale lock.')
    with os.fdopen(fd,'w') as f: f.write(str(os.getpid()))
    def cleanup():
        stop_child()
        if lock.exists() and lock.read_text().strip()==str(os.getpid()): lock.unlink()
    atexit.register(cleanup)
    def interrupted(*_): raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM,interrupted)
    out=ROOT/'var/training/offline-pack-v1'/time.strftime('%Y%m%d-%H%M%S'); out.mkdir(parents=True,exist_ok=False)
    (out/'preflight.json').write_text(json.dumps(info,indent=2))
    print('RESULTS:',out,flush=True)
    # Every run is reproducible from its own data/schema snapshot.
    shutil.copytree(HERE,out/'package',ignore=shutil.ignore_patterns('__pycache__'))
    package=out/'package'
    n=sum(1 for _ in (package/'data/train.jsonl').open())
    iters=a.iters or min(600,n*2)
    config={'model':str(MODEL),'train':True,'data':str(package/'data'),'adapter_path':str(out/'adapter'),'fine_tune_type':'lora','optimizer':'adam','num_layers':4,'batch_size':1,'iters':iters,'learning_rate':2e-5,'steps_per_report':10,'steps_per_eval':25,'val_batches':-1,'save_every':25,'max_seq_length':1024,'grad_checkpoint':True,'mask_prompt':True,'seed':27,'lora_parameters':{'rank':8,'scale':16.0,'dropout':0.0}}
    if previous:
        config['resume_adapter_file']=str(previous/'adapter/best.safetensors')
        (out/'continuation.json').write_text(json.dumps({'source':str(previous),'checkpoint':'best.safetensors','optimizer':'fresh Adam state; weight continuation, not exact resume'},indent=2))
    if a.smoke:
        config.update(iters=2,steps_per_report=1,steps_per_eval=2,save_every=1,val_batches=2)
    # JSON is valid YAML and is accepted by this installed MLX-LM CLI.
    cfg=out/'config.json'; cfg.write_text(json.dumps(config,indent=2))
    def run(cmd,name): guard(cmd,out/f'{name}.log',a.swap_limit_mb,a.stage_hours*3600)
    evaluator=[sys.executable,str(package/'evaluate.py'),'--model',str(MODEL)]
    try:
        if previous: shutil.copy2(previous/'before.json',out/'before.json')
        else: run(evaluator+['--out',str(out/'before.json')],'before')
        # Set a bounded MLX cache in the training process before invoking the installed CLI.
        entry="import mlx.core as mx; mx.set_cache_limit(128*2**20); from mlx_lm.lora import main; main()"
        run([sys.executable,'-c',entry,'--config',str(cfg)],'train')
        vals={int(i):float(v) for i,v in re.findall(r'Iter (\d+): Val loss ([\d.eE+-]+)',(out/'train.log').read_text())}
        checkpoints={i:out/'adapter'/f'{i:07d}_adapters.safetensors' for i in vals if (out/'adapter'/f'{i:07d}_adapters.safetensors').exists()}
        if not checkpoints: raise RuntimeError('No validation-scored saved checkpoint; candidate not evaluated.')
        best=min(checkpoints,key=lambda i:vals[i]); shutil.copy2(checkpoints[best],out/'adapter/adapters.safetensors')
        if a.smoke:
            (out/'report.json').write_text(json.dumps({'status':'continuation_smoke_passed','selection':selection,'note':'Two updates and two-batch validation only; no quality claim.'},indent=2))
            print('Continuation smoke passed:',out,flush=True)
            return
        run(evaluator+['--adapter',str(out/'adapter'),'--out',str(out/'after.json')],'after')
        before=json.loads((out/'before.json').read_text()); after=json.loads((out/'after.json').read_text())
        report={'status':'complete_candidate_not_activated','iterations':iters,'selected_iteration':best,'validation_losses':vals,'before':before['metrics'],'after':after['metrics'],'adapter':str(out/'adapter'),'limits':'Compared to unadapted Qwen with identical oracle lanes, not the currently deployed assistant. Inspect text replies and integrate runtime prompt format before adoption.'}
        (out/'report.json').write_text(json.dumps(report,indent=2)); print(json.dumps(report,indent=2),flush=True)
    except BaseException as e:
        (out/'failure.txt').write_text(f'{type(e).__name__}: {e}\n'); raise
if __name__=='__main__': main()
