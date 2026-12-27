"""Installed MLX-LM training API with validation-synchronous best-weight capture."""
import json, math, sys, types
from pathlib import Path
import mlx.core as mx
import numpy as np
from mlx.utils import tree_flatten
from mlx_lm import load
from mlx_lm.lora import CONFIG_DEFAULTS, build_parser, train_model
from mlx_lm.tuner.callbacks import TrainingCallback
from mlx_lm.tuner.datasets import CacheDataset, load_dataset
from mlx_lm.tuner.trainer import evaluate

def main():
    config=json.loads(Path(sys.argv[1]).read_text())
    args=vars(build_parser().parse_args([]))
    for k,v in CONFIG_DEFAULTS.items():
        if args.get(k) is None: args[k]=v
    args.update(config); args=types.SimpleNamespace(**args)
    np.random.seed(args.seed); mx.random.seed(args.seed); mx.set_cache_limit(64*2**20)
    model,tok=load(args.model,tokenizer_config={'local_files_only':True,'trust_remote_code':False})
    train,valid,_=load_dataset(args,tok)
    out=Path(args.adapter_path); out.mkdir(parents=True,exist_ok=True)
    class Best(TrainingCallback):
        def __init__(self): self.best=float('inf'); self.selected=None; self.history=[]
        def on_val_loss_report(self,info):
            loss=float(info['val_loss']); assert math.isfinite(loss),'Nonfinite validation loss'
            self.history.append({'iteration':info['iteration'],'loss':loss})
            if loss<self.best:
                self.best=loss; self.selected=info['iteration']
                mx.save_safetensors(str(out/'best.safetensors'),dict(tree_flatten(model.trainable_parameters())))
            (out/'selection.json').write_text(json.dumps({'selected_iteration':self.selected,'best_validation_loss':self.best,'validation_history':self.history},indent=2))
        def on_train_loss_report(self,info):
            assert math.isfinite(float(info['train_loss'])),'Nonfinite training loss'
            mx.clear_cache()
    callback=Best()
    train_model(args,model,train,valid,training_callback=callback)
    # Include the final saved weights using loss measured on those exact weights.
    loss=evaluate(model,CacheDataset(valid),batch_size=1,num_batches=args.val_batches,max_seq_length=args.max_seq_length)
    callback.on_val_loss_report({'iteration':args.iters,'val_loss':float(loss)})
    import shutil
    shutil.copy2(out/'best.safetensors',out/'adapters.safetensors')
    print((out/'selection.json').read_text(),flush=True)
if __name__=='__main__': main()
