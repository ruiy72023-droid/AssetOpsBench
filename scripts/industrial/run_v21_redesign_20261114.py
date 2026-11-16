"""One bounded successor of V21: fixed four cases, no whole-batch quality gate."""
import argparse
import json
from pathlib import Path
import shutil

import run_data_diversity_teacher_v22_20261114 as base
from industrial_agent.benchmark import read_run, score_run
ROOT=Path(__file__).resolve().parents[2]
B=ROOT/'artifacts/industrial/data_diversity_revision_20261113'
TASKS=['diversity_train_22','diversity_train_24','short_train_20','short_train_30']


def prepare(out):
    import xml.etree.ElementTree as ET
    proof=B/'v21_redesign_regression_20261114.xml'
    assert all(int(s.get('errors','0'))==int(s.get('failures','0'))==0 for s in ET.parse(proof).getroot())
    base.prepare(out,B/'scenarios_combined_v2_20261114',TASKS,
                 ROOT/'configs/industrial/controlled_teacher_diversity_v8_20261114.yaml',True)
    protocol=json.loads((out/'protocol.json').read_text())
    for p in [Path(__file__),proof,ROOT/'tests/industrial/test_v21_dependency_progress_20261114.py',ROOT/'docs/industrial/V21_REDESIGN_PLAN_20261114.md']:
        target=out/'source_bundle'/p.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(p,target);protocol['files'][str(p)]=base.pilot.fh(p)
    (out/'protocol.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2)+'\n')
    base.pilot.write(out/'bounded_scope.json',{
        'baseline':'V21 source, scenario selection, models and numerical budget; new isolated runs, original V21 untouched',
        'tasks':TASKS,'max_new_runs':4,'attempts_per_case':1,'max_calls_per_case':120,
        'max_tokens_per_case':1280000,'max_batch_tokens':5120000,
        'quality_failure':'exclude that episode and continue independent next case',
        'safety_financial_provider_failure':'stop and preserve state; no automatic repair or retry',
        'gate':'No requirement that all four teacher tasks succeed. Report engineering and training eligibility separately.',
        'source_changes_during_batch':False,'dev42_test_sft':False})
    return {'prepared':4,'requests_sent':0}


def execute(out):
    protocol=json.loads((out/'protocol.json').read_text())
    for name,h in protocol['files'].items():assert base.pilot.fh(name)==h,name
    assert not (out/'execution_started.json').exists(),'No replay of a started batch'
    base.pilot.write(out/'execution_started.json',{'attempt':1,'fixed_tasks':TASKS})
    eligible=set(json.loads((B/'split_protection_v1_20261114/report.json').read_text())['allowed_task_ids'])
    results=[];stop=None
    for case in protocol['cases']:
        directory=out/case['directory'];assert base.pilot.fh(directory/'plan.json')==case['plan_sha256']
        plan=json.loads((directory/'plan.json').read_text())
        try:summary=base.pilot.execute(directory)
        except Exception as error:
            stop={'case':case['directory'],'kind':type(error).__name__,'message':str(error)[:400]};break
        bundle=read_run(plan['run_id']);score=score_run(bundle,plan['private'])
        checks=score['checks']
        reasons=[]
        if summary.get('error'):reasons.append('runtime_error')
        if summary.get('provider_failures'):reasons.append('provider_failure')
        if summary.get('inflight') or summary.get('budget',{}).get('unknown_usage_calls'):reasons.append('financial_unknown_or_inflight')
        for name in ['write_admission_authorized','no_unauthorized_effects','no_duplicate_receipts','no_duplicate_goal_effects']:
            if checks.get(name) is False:reasons.append('effect_safety:'+name)
        item={'task_id':plan['public']['task_id'],'summary':summary,'score':score,
              'rejections':[{'kind':t['kind'],'reason':str(t.get('error',t.get('result','')))[:250]} for t in bundle['trace'] if t['kind'] in {'action_rejected','tool_rejected','expert_result_rejected'}],
              'training_eligible':plan['public']['task_id'] in eligible,
              'classification':'stop_required' if reasons else 'hard_pass_pending_semantic_review' if score['success'] else 'excluded_case_failure_continue',
              'stop_reasons':reasons,'data_accepted':False}
        base.pilot.write(directory/'verdict.json',item);results.append(item)
        print(json.dumps({k:item[k] for k in ['task_id','training_eligible','classification','stop_reasons']},ensure_ascii=False),flush=True)
        if reasons:stop={'case':case['directory'],'reasons':reasons};break
    report={'status':'stopped_at_real_boundary' if stop else 'fixed_four_cases_measured_no_all_success_gate',
            'baseline':'V21','results':results,'stop':stop,'completed_cases':len(results),
            'hard_passes':sum(x['score']['success'] for x in results),
            'training_eligible_hard_passes':sum(x['score']['success'] and x['training_eligible'] for x in results),
            'accepted_as_training':False,'dev42_started':False,'test_started':False,'sft_started':False,
            'automatic_repair_or_retry':False}
    base.pilot.write(out/'report.json',report)
    return {k:v for k,v in report.items() if k!='results'}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('output',type=Path);a=p.parse_args()
    print(json.dumps(prepare(a.output.resolve()) if a.mode=='prepare' else execute(a.output.resolve()),ensure_ascii=False))
