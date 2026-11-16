"""Check the final view with the established loader; odd full input needs one pair."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
from local_4b_identity import sha

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    import pandas as pd
    rows = list(map(json.loads,args.data.read_text().splitlines()))
    count = len(rows); assert count >= 40
    out = args.output.resolve(); out.mkdir(parents=True,exist_ok=False)
    worker = ROOT/'scripts/industrial/audit_4b_final_loader_resume_20261114.py'
    plan = {'data_sha256':sha(args.data),'model':'Qwen/Qwen3-4B',
            'model_revision':'3101254bbe4169895668a0e7653c3fd1f313576e',
            'row_count':count,'odd_count':count if count%2 else count-1,
            'batch_size':2,'workers':8,'checkpoint_after_batches':17,
            'source':{str(p):sha(p) for p in [Path(__file__).resolve(),worker,ROOT/'src/industrial_agent/training/verl_data.py']},
            'no_model_training':True,'duplicate_odd_check_omitted':bool(count%2)}
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    pd.DataFrame([{'messages':r['messages']+[{'role':'assistant','content':r['completion']}],
                   'enable_thinking':False} for r in rows]).to_parquet(out/'train.parquet',index=False)
    cases = ['full'] if count%2 else ['full','odd']
    reports = {}
    for case in cases:
        for resume in [False,True]:
            command = [sys.executable,str(worker),'--worker','--output',str(out)]
            if case == 'odd': command.append('--odd')
            if resume: command.append('--resume')
            subprocess.run(command,check=True)
            name = case+('_resume' if resume else '_continuous')
            reports[name] = json.loads((out/(name+'.json')).read_text())
        continuous,resumed = reports[case+'_continuous'],reports[case+'_resume']
        assert continuous['remaining_batches'] == resumed['remaining_batches']
        flat = [x['index'] for batch in continuous['all_batches'] for x in batch]
        assert sorted(flat) == list(range(plan['odd_count'] if case=='odd' else count))
    assert len(reports[('full' if count%2 else 'odd')+'_continuous']['all_batches'][-1]) == 1
    result = {'status':'passed','data_sha256':sha(args.data),'rows':count,
              'plan_sha256':sha(out/'plan.json'),'all_final_rows_seen_exactly_once':True,
              'new_process_resume_same_indices_tokens_and_masks':True,'odd_tail_size':1,
              'formal_batch_size':2,'workers':8,'subprocesses':2*len(cases),
              'duplicate_odd_check_omitted':bool(count%2),'model_training':False,
              'reports':{name:sha(out/(name+'.json')) for name in reports}}
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)

if __name__ == '__main__': main()
