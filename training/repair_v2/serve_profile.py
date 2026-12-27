"""Opt-in entrypoint for the existing model server; no production source edits."""
import importlib.util,os,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false',BONSAI_MODEL=str(ROOT/'models/qwen3-4b-instruct-2507-4bit'),BONSAI_ADAPTER='')
sys.path.insert(0,str(ROOT/'training/offline_pack_v1'))
from runtime_profile import enhance_messages
spec=importlib.util.spec_from_file_location('repair_bonsai_server',ROOT/'services/bonsai/server.py')
server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
original_build=server.build_prompt;original_pin=server.pin_prefix
def build_prompt(messages,tools,max_tokens):return original_build(enhance_messages(messages,tools),tools,max_tokens)
def pin_prefix(messages,tools):return original_pin(enhance_messages(messages,tools),tools)
server.build_prompt=build_prompt;server.pin_prefix=pin_prefix
original_validate=server.validate
def validate(body):
    messages,maximum,temp,tools=original_validate(body)
    if 'temperature' not in body and tools and messages and messages[0].get('content','').startswith('You are Local Assistant,'):
        temp=0.0
    return messages,maximum,temp,tools
server.validate=validate
def profile_status(self):
    self.send_json(200,{'profile':'repair-v2','adapter':None,'default_main_chat_temperature':0.0,'executor_changed':False})
server.Handler.profile_status=profile_status
server.Handler.routes=dict(server.Handler.routes)
server.Handler.routes[('GET','/profile')]='profile_status'
server.info['repair_profile']='repair-v2-runtime-candidate' 
if __name__=='__main__':server.serve(server.Handler,server.PORT)
