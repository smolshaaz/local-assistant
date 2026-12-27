import sys,json,hashlib
from pathlib import Path
H=Path(__file__).resolve().parent;sys.path.insert(0,str(H.parent/'offline_pack_v1'))
from build import call,tag
rows=[]
def add(text,lane='calls',calls=None,must=None,history=None):
 rows.append({'id':hashlib.sha256((text+json.dumps(history)).encode()).hexdigest()[:16],'family':'binding_'+str(len(rows)),'lane':lane,'text':text,'history':history or [],'calls':calls or [],'reply':'','must':must or [],'must_not':[],'split':'test'})
for t in ['Ring them for me','Call the person I mean','Give that friend a call','Call her now','Start a call with him','Call whoever I was thinking of']:
 add(t,must=['who|which|name|specif|contact|person'])
for name in ['Anaya','Kabir','Rohan']:
 add('Audio call '+name,calls=[call('call_contact',name=name,via='facetime_audio')])
 add('Audio only please',calls=[call('call_contact',name=name,via='facetime_audio')],history=[{'role':'user','content':'Call '+name},{'role':'assistant','content':'Audio or video?'}])
add('Do not call anyone. What does a video call include?',must=['video|camera|see'])
add('I was thinking about calling Anaya later',must=[])
add('',lane='notes',must=['permission'],history=[{'role':'user','content':'Save a note saying Lunch at one.'},{'role':'assistant','content':tag(call('create_note',text='Lunch at one.'))},{'role':'tool','content':json.dumps({'ok':False,'verified':False,'message':'Notes permission denied. Nothing saved.'})}])
add('',lane='screen',must=['permission|accessibility'],history=[{'role':'user','content':'Click Continue'},{'role':'assistant','content':tag(call('click_ui',target='Continue'))},{'role':'tool','content':json.dumps({'ok':False,'verified':False,'message':'Accessibility permission denied. No click performed.'})}])
add('Rewrite here: He were early.',lane='writing',must=['he was early'])
add('Explain the words press Cancel without pressing anything.',lane='screen',must=['cancel|dismiss|stop|close'])
(H/'binding-holdout.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in rows))
print('New identity/context checks:',len(rows))
