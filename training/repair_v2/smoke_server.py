"""Exercise the opt-in HTTP server on a separate port; never run a Mac tool."""
import os,json,subprocess,sys,time,urllib.request
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'training/offline_pack_v1'))
from runtime_profile import RUNTIME,compatible
from probe import parse,clean
OUT=ROOT/'var/training/repair-v2';port=18712
# Refuse to disturb an existing process listening on the isolated smoke port.
import socket
s=socket.socket();s.bind(('127.0.0.1',port));s.close()
token=(ROOT/'var/secrets/token').read_text().strip()
def request(path,body=None):
    req=urllib.request.Request(f'http://127.0.0.1:{port}'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    return urllib.request.urlopen(req,timeout=90)
env=dict(os.environ,BONSAI_PORT=str(port),BONSAI_CACHE_MB='64',BONSAI_IDLE_UNLOAD_S='0')
with (OUT/'profile-server.log').open('w') as log:
    child=subprocess.Popen([sys.executable,str(HERE/'serve_profile.py')],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
    results=[]
    try:
        for attempt in range(90):
            if child.poll() is not None:raise RuntimeError('Server exited; see profile-server.log')
            try:
                with request('/profile') as r:info=json.load(r)
                assert info['profile']=='repair-v2';break
            except (OSError,urllib.error.URLError):time.sleep(.5)
        else:raise RuntimeError('Server did not become ready')
        permission_only='--permission-only' in sys.argv
        cases=[('writing','Please fix this sentence here: We is ready.',True),('calls','Call that person',False),('media','Set volume to 45 percent',True)]
        if permission_only:cases=[('notes','',True)]
        for lane,text,stream in cases:
            e={'lane':lane,'text':text,'history':[],'calls':[],'reply':''}
            if lane=='notes':
                e['history']=[{'role':'user','content':'Save a note saying Lunch at one.'},{'role':'assistant','content':'<tool_call>\n{"name":"create_note","arguments":{"text":"Lunch at one."}}\n</tool_call>'},{'role':'tool','content':'create_note: failed — Notes permission denied. Nothing saved.'}]
            row=compatible(e,False)
            body={**row,'stream':stream,'max_tokens':160,'pin_system':False}
            with request('/chat',body) as response:
                if stream:
                    done=None
                    for line in response:
                        item=json.loads(line)
                        if item.get('done'):done=item
                    assert done is not None,'Missing streamed completion'
                else:done=json.load(response)
            answer=clean(done['text']);calls=parse(answer)
            if lane=='writing':ok=calls==[] and 'we are ready' in answer.lower()
            elif lane=='calls':ok=calls==[] and any(x in answer.lower() for x in ['who','which','name','specif'])
            elif lane=='notes':ok=calls==[] and 'permission' in answer.lower() and any(w in answer.lower() for w in ['denied','not','couldn','unable','can’t'])
            else:ok=calls==[{'name':'set_volume','arguments':{'percent':45}}]
            results.append({'lane':lane,'text':text,'answer':answer,'ok':ok,'stream':stream,'prompt_tokens':done['prompt_tokens'],'milliseconds':done['total_ms']})
            print(lane,ok,answer,flush=True)
        (OUT/('server-permission-smoke.json' if permission_only else 'server-smoke.json')).write_text(json.dumps({'profile':info,'results':results,'passed':all(x['ok'] for x in results),'real_tools_executed':False},indent=2))
        assert all(x['ok'] for x in results),'Server behavior smoke failed'
    finally:
        child.terminate()
        try:child.wait(timeout=10)
        except subprocess.TimeoutExpired:child.kill();child.wait()
