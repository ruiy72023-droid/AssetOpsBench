import importlib.util,json,time
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]

def module():
    import sys
    sys.path.insert(0,str(ROOT/'scripts/industrial'))
    spec=importlib.util.spec_from_file_location('normal_driver',ROOT/'scripts/industrial/run_normal_primary_20261117.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

@pytest.mark.parametrize('change',['unapproved','wrong_scope','wrong_plan','expired','no_actual_reply'])
def test_exact_scope_grant_rejects_unapproved_or_mismatched_new_operation(tmp_path,change):
    m=module();plan={'operation_id':'new_normal_scope'};scope={'endpoint':'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions','models':['glm-5.3-flash']}
    (tmp_path/'plan.json').write_text(json.dumps(plan));(tmp_path/'egress_scope_NOT_AUTHORIZED.json').write_text(json.dumps(scope));grant={'approved':True,'operation_id':plan['operation_id'],'plan_sha256':m.sha(tmp_path/'plan.json'),'scope_sha256':m.sha(tmp_path/'egress_scope_NOT_AUTHORIZED.json'),'endpoint':scope['endpoint'],'models':scope['models'],'explicit_user_reply':'Approve this exact scope','expires_unix':time.time()+3600}
    if change=='unapproved':grant['approved']=False
    if change=='wrong_scope':grant['scope_sha256']='wrong'
    if change=='wrong_plan':grant['plan_sha256']='wrong'
    if change=='expired':grant['expires_unix']=0
    if change=='no_actual_reply':grant['explicit_user_reply']=''
    path=tmp_path/'grant.json';path.write_text(json.dumps(grant))
    with pytest.raises(AssertionError):m.require_grant(tmp_path,path)

def test_preparation_does_not_automatically_authorize_or_activate_training():
    source=(ROOT/'scripts/industrial/review_normal_decisions_20261117.py').read_text();assert 'grant.update(approved=True' not in source
    source=(ROOT/'scripts/industrial/run_normal_primary_20261117.py').read_text();assert "'formal_sft_activated':False" in source and 'run_verl_4b_formal.py' not in source
