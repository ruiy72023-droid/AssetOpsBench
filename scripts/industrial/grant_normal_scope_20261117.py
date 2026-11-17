"""Bind the actual stage1-7 user reply to an exact prepared child operation."""
import argparse,json,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'scripts/industrial')]
from local_4b_identity import sha
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
def main():
    p=argparse.ArgumentParser();p.add_argument('kind',choices=['teacher','base','review']);p.add_argument('directory',type=Path);a=p.parse_args();out=a.directory.resolve();parent=BASE/'explicit_user_stage1_7_grant.json';grant=json.loads(parent.read_text());scope=json.loads(Path(grant['scope_file']).read_text())
    assert grant['approved'] and grant['explicit_user_reply']=='批准上述第1—7步固定外发范围' and grant['user_reply_reference']=='request_user_input_async/call_a7f3799ab6954bc4abc7dda906cc2293/question0'
    assert sha(Path(grant['scope_file']))==grant['scope_sha256'] and time.time()<grant['expires_unix']
    assert grant['stop_after_step']==7 and not grant['sft_allowed']
    if a.kind=='review':
        g=json.loads((out/'approval_template_NOT_AUTHORIZED.json').read_text());assert g['endpoint']==scope['deepseek']['endpoint'] and g['model']==scope['deepseek']['model'] and g['calls']<=scope['deepseek']['max_requests_total']
        g.update(approved=True,expires_unix=grant['expires_unix'],user_instruction_reference=grant['user_reply_reference']+': '+grant['explicit_user_reply'],parent_grant_sha256=sha(parent));target=out/'explicit_review_grant.json'
    else:
        plan=json.loads((out/'plan.json').read_text());egress=json.loads((out/'egress_scope_NOT_AUTHORIZED.json').read_text());allowed=scope['zhipu'][a.kind]
        assert plan['stage']==a.kind and {c['public']['task_id'] for c in plan['cases']}==set(allowed['tasks'])
        assert egress['endpoint']==scope['zhipu']['endpoint'] and egress['max_provider_requests']<=allowed['max_requests']
        assert set(egress['models'])==set(allowed['models'] if a.kind=='teacher' else [allowed['expert_model']])
        g={'approved':True,'operation_id':plan['operation_id'],'plan_sha256':sha(out/'plan.json'),'scope_sha256':sha(out/'egress_scope_NOT_AUTHORIZED.json'),'endpoint':egress['endpoint'],'models':egress['models'],'explicit_user_reply':grant['explicit_user_reply'],'user_reply_reference':grant['user_reply_reference'],'parent_grant_sha256':sha(parent),'expires_unix':grant['expires_unix'],'automatic_retry':False,'stop_after_step':7};target=out/'explicit_user_egress_grant.json'
    with target.open('x') as f:json.dump(g,f,ensure_ascii=False,indent=2);f.write('\n')
    print({'bound_actual_reply':True,'kind':a.kind,'grant':str(target)})
if __name__=='__main__':main()
