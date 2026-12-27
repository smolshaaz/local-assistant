"""Small base-model QLoRA trial; no empty synthetic reasoning targets."""
import os,sys,json,types,math
from pathlib import Path
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false')
import mlx.core as mx
import numpy as np
from mlx.utils import tree_flatten
from mlx_lm import load
from mlx_lm.lora import CONFIG_DEFAULTS,build_parser,train_model
from mlx_lm.tuner.datasets import ChatDataset
from mlx_lm.tuner.callbacks import TrainingCallback
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
class AnswerDataset(ChatDataset):
    def process(self,d):
        m=d['messages'];assert m[-1]['role']=='assistant'
        prefix=self.tokenizer.apply_chat_template(m[:-1],tools=d.get('tools'),add_generation_prompt=True,return_dict=False)
        answer=self.tokenizer.encode(m[-1]['content']+'<|im_end|>\n',add_special_tokens=False)
        assert len(prefix)+len(answer)<=1024,'Never truncate targets'
        assert answer and prefix
        return prefix+answer,len(prefix)
def main():
    out=Path(sys.argv[1]);out.mkdir(parents=True,exist_ok=False)
    args=vars(build_parser().parse_args([]))
    for k,v in CONFIG_DEFAULTS.items():
        if args.get(k) is None:args[k]=v
    args.update(model=str(ROOT/'models/qwen3-4b-instruct-2507-4bit'),train=True,adapter_path=str(out),data=str(HERE),num_layers=4,batch_size=1,iters=60,learning_rate=5e-6,steps_per_report=5,steps_per_eval=30,val_batches=-1,save_every=30,max_seq_length=1024,grad_checkpoint=True,mask_prompt=True,seed=84,lora_parameters={'rank':4,'scale':8.0,'dropout':0.0})
    (out/'recipe.json').write_text(json.dumps(args,indent=2));args=types.SimpleNamespace(**args)
    mx.set_cache_limit(64*2**20);mx.random.seed(args.seed);np.random.seed(args.seed)
    model,tok=load(args.model,tokenizer_config={'local_files_only':True,'trust_remote_code':False})
    train=AnswerDataset([json.loads(l) for l in (HERE/'train.jsonl').read_text().splitlines()],tok,mask_prompt=True)
    valid=AnswerDataset([json.loads(l) for l in (HERE/'valid.jsonl').read_text().splitlines()],tok,mask_prompt=True)
    for ds in [train,valid]:
        for row in ds._data:ds.process(row)
    class Save(TrainingCallback):
        def on_train_loss_report(self,info):
            assert math.isfinite(float(info['train_loss']))
            mx.clear_cache()
        def on_val_loss_report(self,info):
            assert math.isfinite(float(info['val_loss']))
            print('VALIDATION_DIAGNOSTIC',info,flush=True)
    train_model(args,model,train,valid,training_callback=Save())
if __name__=='__main__':main()
