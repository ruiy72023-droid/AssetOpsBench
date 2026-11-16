"""User-requested follow-up for the specific pre-action HTTP429 task only.

Original attempt, identity, unknown usage and parent stop stay immutable. A new
run namespace links back explicitly; same public task, scenario and protocol.
Never retries automatically, never reruns the other four batch04 tasks.
"""
import argparse
import copy
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys
import time
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parent))
import expansion_durable_entry_20261116 as original
import expansion_quota_review_20261116 as quota
import run_expansion_campaign_20261116 as campaign

OUT=campaign.OUT/'quota_retry_diversity27'
OLD=campaign.OUT/'batch_04/diversity_train_27'
ID='expansion_campaign_20261116_quota_retry_diversity27'
RUN='env_expansion_20261116_b04_05_quota_retry01'
RESET=datetime(2026,11,16,19,7,14,tzinfo=ZoneInfo('Asia/Shanghai')).timestamp()
REPLY='第4批完整执行完了吗？被智谱429额度限制拒绝的部分之后要重新做，不能就此排除。'

def prepare():
    quota.verify_sources()
    grant=original.driver.check_review_consent(4)
    assert not OUT.exists()
    OUT.mkdir()
    prior=campaign.read(OLD/'plan.json')
    plan=copy.deepcopy(prior)
    plan.update(run_id=RUN,task_scope='/opt/industrial-runtime/runs/'+RUN+'/state.sqlite#task#1',
        operator_stop_path=str(OUT/'STOP_REQUESTED.json'),
        authorization='Actual user amendment: '+REPLY,
        scope='One explicitly requested follow-up of diversity_train_27 after pre-action HTTP429; original attempt retained; not a new condition or independent episode mechanism.')
    changed={k for k in plan if plan[k]!=prior[k]}
    assert changed=={'run_id','task_scope','operator_stop_path','authorization','scope'}
    campaign.write(OUT/'plan.json',plan)
    campaign.write(OUT/'fee_policy.json',{'schema':'current_operation_accounting_only_v1','operation_id':ID,
        'operation_root':str(OUT),'task_ids':['diversity_train_27'],'user_authorized':True,
        'authorization_scope':'same fee preference; exact original recipient/data scope plus actual targeted user retry amendment'})
    cfg=campaign.read(OLD/'pilot_control.json')
    cfg.update(operation_plan=str(OUT/'plan.json'),operation_fee_waiver={'path':str(OUT/'fee_policy.json'),'sha256':campaign.sha(OUT/'fee_policy.json')})
    campaign.write(OUT/'pilot_control.json',cfg)
    campaign.write(OUT/'authorization.json',{'user_authorized':True,'plan_sha256':campaign.pilot.sha(plan),
        'expires_unix':grant['expires_unix'],'instruction_reference':REPLY,
        'file_sha256':{str(p):campaign.sha(p) for p in [OUT/'plan.json',OUT/'fee_policy.json',OUT/'pilot_control.json']}})
    paths=[Path(__file__).resolve(),OLD/'plan.json',OLD/'verdict.json',original.driver.GRANT,
        quota.DECISION,campaign.OUT/'STOP_REQUESTED.json',campaign.OUT/'batch_04/review_and_coverage_closed.json',
        original.OBSERVER/'manifest.json']
    paths.extend(p for p in OUT.iterdir() if p.is_file())
    campaign.write(OUT/'manifest.json',{'operation_id':ID,'task_id':'diversity_train_27',
        'parent_campaign_manifest_sha256':campaign.sha(campaign.OUT/'manifest.json'),
        'actual_user_reply':REPLY,'user_reply_reference':'current conversation: user explicitly requests redo of quota-rejected batch04 case',
        'original_once_only_rule_amended_only_for_this_http429':True,
        'original_run_id':prior['run_id'],'followup_run_id':RUN,'original_reservation_id':quota.RID,
        'old_attempt_is_not_permanent_condition_exclusion':True,'old_unknown_usage_retained':True,
        'models_public_private_budget_generation_unchanged':True,'allowed_plan_metadata_deltas':sorted(changed),
        'not_before_unix':RESET,'not_before_local':'2026-11-16 19:07:14 Asia/Shanghai',
        'max_followup_attempts':1,'max_calls':120,'global_teacher_call_ceiling':4200,
        'automatic_retry':False,'requests_sent':0,'files':{str(p):campaign.sha(p) for p in paths}})
    return {'prepared_task':'diversity_train_27','requests_sent':0,'not_before_local':'2026-11-16 19:07:14 Asia/Shanghai','parent_teacher_stop_retained':True}


def check():
    quota.verify_sources()
    original.authorization.require_grant(original.driver.GRANT,4)
    m=campaign.read(OUT/'manifest.json')
    for path,digest in m['files'].items():assert campaign.sha(path)==digest,path
    assert m['actual_user_reply']==REPLY and m['task_id']=='diversity_train_27'
    assert not (OUT/'OPERATION_CLOSED.json').exists() and not (OUT/'STOP_REQUESTED.json').exists()
    assert not (OUT/'started.json').exists(),'Follow-up already attempted; no automatic replay'
    assert not (Path('/opt/industrial-runtime/runs')/RUN).exists()
    return m


def execute():
    m=check()
    assert time.time()>=m['not_before_unix'],'Wait for the provider-reported quota reset; no early request'
    # Only this named amendment can execute despite the immutable parent stop.
    # The five-task parent entry and remaining batches remain stopped.
    cfg=campaign.read(OUT/'pilot_control.json')
    with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
        counts=db.execute('SELECT count(*) FROM operation_accounting WHERE operation_id IN (?,?)',(campaign.OP_ID,ID)).fetchone()[0]
        assert counts+120<=4200
    writer=original.durable.DurableWriter(OUT,original.SPOOL/'quota_retry_diversity27')
    old_write=campaign.pilot.write
    campaign.pilot.write=writer
    try:
        summary=campaign.pilot.execute(OUT)
        from industrial_agent.benchmark import read_run,score_run
        from run_v21_remaining4_20261115 import classify
        result={'task_id':'diversity_train_27',**classify(summary,score_run(read_run(RUN),campaign.read(OUT/'plan.json')['private']))}
        writer(OUT/'verdict.json',result)
        writer(OUT/'report.json',{'operation_id':ID,'results':[result],'automatic_retry':False,
            'original_attempt_retained':True,'source_and_independent_semantic_review_still_required':True,'data_accepted':False})
        return {'task_id':'diversity_train_27','classification':result['classification'],'data_accepted':False}
    finally:
        campaign.pilot.write=old_write

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['prepare','check','execute']);a=parser.parse_args()
    value=prepare() if a.mode=='prepare' else {'prepared_task':check()['task_id'],'requests_sent':0} if a.mode=='check' else execute()
    print(json.dumps(value,ensure_ascii=False),flush=True)
