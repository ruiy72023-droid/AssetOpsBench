"""New inference/loader proof; reuse only numerically identical training proof."""
import json,os,subprocess,sys,time
from pathlib import Path
from local_4b_identity import ROOT,sha

def main():
    art=ROOT/'artifacts/industrial';out=art/'qwen3_4b_reserve4096_acceptance_20261113';out.mkdir(exist_ok=False)
    old=ROOT/'configs/industrial/verl_4b_context_2048_candidate_20261113.json';profile=ROOT/'configs/industrial/verl_4b_context_4096_candidate_20261113.json'
    a=json.loads(old.read_text());b=json.loads(profile.read_text())
    assert a['context']==b['context']==49152 and a['model_overrides']==b['model_overrides']
    assert a['base_revision']==b['base_revision'] and a['base_model']==b['base_model'] and b['output_reserve']==4096
    data=art/'final_candidate_v2_20261113/train.jsonl';oldproof=art/'qwen3_4b_numeric_acceptance_pipeline_20261113/result.json'
    assert json.loads(oldproof.read_text())['status']=='passed_all_technical_continuations'
    frozen={str(p):sha(p) for p in [Path(__file__),old,profile,data,oldproof,ROOT/'configs/industrial/verl_4b_formal_numeric_unaccepted_20261113.yaml',
        ROOT/'scripts/industrial/audit_4b_full_reserved_output_20261113.py',ROOT/'scripts/industrial/audit_4b_adapter_full_output_20261113.py',ROOT/'scripts/industrial/audit_boundary_supplement_verl.py',ROOT/'scripts/industrial/local_4b_identity.py']}
    (out/'plan.json').write_text(json.dumps({'status':'frozen_before_new_inference','files':frozen,'model_overrides_identical':True,
        'context':49152,'old_output_reserve':2048,'new_output_reserve':4096,'training_configuration_unchanged':True,
        'reuse_scope':'Existing actual 4B 49K/21, gradient, optimizer, loader and tail proofs remain applicable to identical training math. New reserve requires fresh exact-file format and base/LoRA full-output inference.'},indent=2)+'\n')
    def run(stage,script,*args):
        for p,h in frozen.items():assert sha(p)==h,p
        with (out/(stage+'.log')).open('x') as log:
            subprocess.run([sys.executable,str(ROOT/'scripts/industrial'/script),*map(str,args)],cwd=ROOT,
                env={**os.environ,'PYTHONPATH':str(ROOT/'src'),'CUDA_VISIBLE_DEVICES':'1'},stdout=log,stderr=subprocess.STDOUT,check=True)
    official=art/'final_candidate_4096_audit_20261113/official_verl_audit.json';deadline=time.monotonic()+600
    while not official.exists():assert time.monotonic()<deadline,'official 1190-row audit missing';time.sleep(5)
    report=json.loads(official.read_text());assert report['data_sha256']==sha(data) and report['rows']==1190 and report['output_reserve']==4096 and not report['truncation']
    outputs={}
    for kind,script in [('base','audit_4b_full_reserved_output_20261113.py'),('adapter','audit_4b_adapter_full_output_20261113.py')]:
        directory=art/f'qwen3_4b_{kind}_full_output4096_20261113'
        args=['--output',directory,'--data',data,'--profile',profile]
        if kind=='adapter':args+=['--adapter',art/'qwen3_4b_numeric_adapter_export_20261113/lora_adapter']
        run(kind,script,*args);r=json.loads((directory/'result.json').read_text())
        assert r['status']=='passed' and r['prompt_tokens']==45056 and r['actual_new_tokens']==4096 and r['total_tokens']==49152
        assert r['seconds']<300,'complete reserved generation exceeds current common inference timeout'
        outputs[kind]={'path':str(directory/'result.json'),'sha256':sha(directory/'result.json')}
        print(json.dumps({'kind':kind,'status':'passed','seconds':r['seconds']}),flush=True)
    original=art/'final_candidate_v2_20261113/data_card.json';card=json.loads(original.read_text())
    assert card['data_sha256']==sha(data) and card['status']=='accepted_for_sft'
    card['previous_data_card']={'path':str(original),'sha256':sha(original),'rewritten':False}
    card['official_loader_audit']={'path':str(official),'sha256':sha(official)}
    card['inference_profile']={'path':str(profile),'sha256':sha(profile),'output_reserve':4096,'training_context':49152,'training_math_unchanged':True}
    target=original.with_name('data_card_reserve4096.json')
    with target.open('x') as f:json.dump(card,f,indent=2);f.write('\n')
    result={'status':'passed_reserve4096_with_unchanged_training_math','plan_sha256':sha(out/'plan.json'),
        'training_proof':{'path':str(oldproof),'sha256':sha(oldproof),'model_overrides_identical':True,'training_config_unchanged':True},
        'official_audit':{'path':str(official),'sha256':sha(official)},'full_outputs':outputs,
        'data_card':{'path':str(target),'sha256':sha(target)},'formal_sft_activated':False}
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'status':result['status']}))

if __name__=='__main__':main()
