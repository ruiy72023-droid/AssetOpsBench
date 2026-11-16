"""Compare actual custom tokens/labels with pinned official Verl dataset."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))


def main():
    import pandas as pd
    from omegaconf import OmegaConf
    from transformers import AutoTokenizer
    from verl.utils.dataset.multiturn_sft_dataset import MultiTurnSFTDataset
    from industrial_agent.training.objectives import encode_decision
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--parquet',required=True);p.add_argument('--output',required=True);p.add_argument('--context',type=int,default=49152);a=p.parse_args()
    out=Path(a.output)
    if out.exists():raise ValueError('versioned output already exists')
    tokenizer=AutoTokenizer.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
    dataset=MultiTurnSFTDataset(a.parquet,tokenizer,OmegaConf.create({'max_length':a.context,'truncation':'error','pad_mode':'no_padding'}))
    raw=Path(a.data).read_bytes();rows=[json.loads(x) for x in raw.splitlines()]
    if len(rows)!=len(dataset):raise ValueError('row count mismatch')
    provenance=pd.read_parquet(a.parquet)['episode_id'].tolist();maximum=tokens=0
    for i,row in enumerate(rows):
        if provenance[i]!=row['episode_id']:raise ValueError('native row order mismatch')
        custom=encode_decision(tokenizer,row['messages'],row['completion'],a.context,include_template_suffix=True)
        native=dataset[i];ids=native['input_ids'].tolist();mask=native['loss_mask'].tolist()
        if ids!=custom['input_ids'] or mask!=[int(label!=-100) for label in custom['labels']]:raise ValueError('token/loss mask mismatch at row '+str(i))
        maximum=max(maximum,len(ids));tokens+=sum(mask)
        if (i+1)%100==0:print(json.dumps({'matched_rows':i+1}),flush=True)
    report={'status':'passed','rows':len(rows),'maximum_sequence_tokens':maximum,'supervised_tokens':tokens,
            'data_sha256':hashlib.sha256(raw).hexdigest(),'parquet_sha256':hashlib.sha256(Path(a.parquet).read_bytes()).hexdigest(),
            'custom_and_native_input_ids_equal':True,'custom_and_native_loss_mask_equal':True,
            'template_suffix_included':True,'loss_normalization':'batch_action_tokens','truncation':False,
            'scope':'data and loss-target identity only; precision, capacity, optimizer and rollout equality require separate evidence'}
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report),flush=True)


if __name__=='__main__':main()
