"""Exact tokenizer capacity audit, no truncation or sample deletion."""
import argparse,json,hashlib
from pathlib import Path
from transformers import AutoTokenizer


def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--output',required=True);p.add_argument('--limit',type=int,default=32768);p.add_argument('--output-reserve',type=int,default=1024);a=p.parse_args()
    if a.output_reserve<1 or a.limit<=a.output_reserve:raise ValueError('invalid context/output reservation')
    tokenizer=AutoTokenizer.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
    lengths=[];prompt_lengths=[];over=[]
    for i,line in enumerate(Path(a.data).read_text().splitlines()):
        row=json.loads(line);prompt=tokenizer.apply_chat_template(row['messages'],tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
        n=len(prompt)+len(tokenizer.encode(row['completion'],add_special_tokens=False))+1;lengths.append(n);prompt_lengths.append(len(prompt))
        if n>a.limit or len(prompt)+a.output_reserve>a.limit:over.append({'row':i,'episode_id':row['episode_id'],'length':n,'prompt_tokens':len(prompt),'inference_reserved_total':len(prompt)+a.output_reserve})
    if not lengths:raise ValueError('empty accepted training data')
    report={'data_sha256':hashlib.sha256(Path(a.data).read_bytes()).hexdigest(),'samples':len(lengths),'maximum':max(lengths),'maximum_prompt':max(prompt_lengths),'output_reserve':a.output_reserve,'maximum_inference_reserved_total':max(prompt_lengths)+a.output_reserve,'limit':a.limit,'overflow_count':len(over),'overflows':over,'truncation':False}
    Path(a.output).write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='overflows'}))
    if over:raise SystemExit('capacity audit failed; do not silently drop or truncate overflow samples')

if __name__=='__main__':main()
