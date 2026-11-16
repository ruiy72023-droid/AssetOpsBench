"""Offline paid-API readiness report. No credential read or network request."""
import argparse
import json
import sqlite3
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.config import load_budget
from industrial_agent.api_config import MODELS, provenance, PROFILE_SHA256
from industrial_agent.api_calibration import require_calibration, prompt_contract_sha256
from industrial_agent.account_quota import validate as validate_account_quota


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--output',required=True)
    p.add_argument('--control',default='/opt/data/private/industrial-persistent/api_spending_control.json')
    args=p.parse_args()
    cfg=json.loads(Path(args.control).read_text());budget,source=load_budget();gen=budget['generation']
    try:
        quota=validate_account_quota(cfg)
        quota_status={'binding_valid':True,'source':quota.get('source') if quota else None,
            'independent_routes':quota.get('route_overrides') if quota else None,
            'windows':quota.get('windows') if quota else None,'overage':quota.get('overage') if quota else None}
    except Exception as error:quota_status={'binding_valid':False,'blocked_reason':str(error)}
    cases=[('intent',MODELS['experts'],gen['intent_max_new_tokens']),
           ('coordinator',MODELS['experts'],gen['coordinator_max_new_tokens']),
           ('teacher_coordinator',MODELS['teacher'],gen['coordinator_max_new_tokens']),
           *[('expert_'+role,MODELS['experts'],gen['expert_max_new_tokens']) for role in ('monitoring','knowledge','workorder')],
           ('single_agent',MODELS['experts'],gen['expert_max_new_tokens']),
           ('native_baseline',MODELS['experts'],gen['expert_max_new_tokens']),('judge',MODELS['judge'],gen['judge_max_new_tokens'])]
    cash_status={'configured':bool(cfg.get('cash_budget')),'platform_billed_cny_verified':False}
    if cfg.get('cash_budget'):
        policy=cfg['cash_budget'];cash_status.update(limit_cny=policy['limit_micro_cny']/1e6,allowance=policy['id'])
        try:
            with sqlite3.connect('file:'+cfg['ledger_path']+'?mode=ro',uri=True) as db:
                used=db.execute('SELECT COALESCE(SUM(COALESCE(usage_upper_micro,reserved_micro)),0) FROM cash_reservations WHERE allowance=?',(policy['id'],)).fetchone()[0]
                halted=db.execute('SELECT reason FROM cash_halts WHERE allowance=?',(policy['id'],)).fetchone()
            cash_status.update(usage_based_peak_upper_cny=used/1e6,remaining_project_allowance_cny=(policy['limit_micro_cny']-used)/1e6,halt_reason=halted[0] if halted else None)
        except sqlite3.Error:cash_status['halt_reason']='cash_ledger_unavailable'
    rows=[]
    for purpose,model,maximum in cases:
        reasons=[]
        if model in cfg.get('cash_budget_required_models',[]) and cash_status.get('halt_reason'):
            reasons.append('cash_allowance_halted:'+cash_status['halt_reason'])
        if not quota_status['binding_valid']:reasons.append(quota_status['blocked_reason'])
        if purpose=='judge':
            from industrial_agent.judge_stages import stage_proof
            if not stage_proof(cfg,'review'):reasons.append('judge_staged_identity_structure_review_unpassed')
            from industrial_agent.account_quota import quote
            try:quote(cfg,model,cfg['max_input_bytes'],maximum,purpose=purpose)
            except Exception as error:reasons.append(str(error))
        if not cfg.get('paid_api_enabled'):reasons.append('paid_paused')
        if model not in cfg.get('total_output_limit_validated_models',[]):reasons.append('total_reasoning_output_contract_unvalidated')
        try:require_calibration(cfg,purpose,model,maximum,cfg['max_input_bytes'])
        except Exception as error:reasons.append(str(error))
        if purpose!='judge' and cfg['max_calls']<budget['limits']['api_calls']:
            reasons.append(f"batch_{cfg['max_calls']}_cannot_cover_task_{budget['limits']['api_calls']}_call_envelope")
        rows.append({'purpose':purpose,'model':model,'max_output_tokens':maximum,'ready':not reasons,'blocked_reasons':reasons})
    report={'schema':'industrial_api_readiness_v1','as_of_client_date':'2026-11-08','mode':'offline_no_credentials_no_network',
            'cash_status':cash_status,'api':provenance(),'budget':budget,'budget_source':source,'purpose_readiness':rows,'account_quota':quota_status,
            'generation_calibration_findings':cfg.get('generation_calibration_findings',{}),
            'prompt_contract_sha256':prompt_contract_sha256(),'api_profile_sha256':PROFILE_SHA256,
            'token_sufficiency_accepted':False,'paid_requests':0,
            'summary':{'paid_generation_enabled':gen['paid_summary_enabled'],'summary_strategy':'program_facts_for_remote_coordinator',
                       'max_inflight':cfg.get('max_inflight',1),
                       'output_utilization_warning_ratio':cfg.get('output_utilization_warning_ratio',0.9),
                       'complete_near_cap_output_policy':'retain_valid_output_and_warn; no automatic retry or increase'},
            'limits_of_proof':['No local test establishes remote token sufficiency or a server billing cap.',
                               'Calibration must cover actual prompts, long evidence, tool JSON and reasoning plus visible output.',
                               'No automatic increase, reasoning reduction, provider fallback or restarted old queue.']}
    out=Path(args.output);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'purposes':len(rows),'ready':sum(r['ready'] for r in rows),'paid_requests':0,'token_sufficiency_accepted':False}))


if __name__=='__main__':main()
