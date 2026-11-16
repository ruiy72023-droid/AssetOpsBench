"""Bounded, serial teacher pilot for genuinely different simulation mechanisms.

Reuses exact-scope billing/reservations. No automatic admission, base eval or SFT.
"""
import argparse
import hashlib
import json
import shutil
from pathlib import Path
import run_glm_boundary_budget_pilot_v7_20261114 as pilot
from industrial_agent.benchmark import read_run,score_run
from industrial_agent.environment.boundary_interventions import audit_boundary_trace
ROOT=Path(__file__).resolve().parents[2]


def prepare(out, dataset_override=None, selected_override=None, budget_override=None, continue_quality_failures=False):
    out.mkdir(parents=True,exist_ok=False)
    dataset=Path(dataset_override).resolve() if dataset_override else ROOT/'artifacts/industrial/data_diversity_revision_20261113/scenarios_v1'
    budget=Path(budget_override).resolve() if budget_override else ROOT/'configs/industrial/controlled_teacher_diversity_v6_20261114.yaml'
    import yaml
    limits=yaml.safe_load(budget.read_text())['limits']
    reach=ROOT/'artifacts/industrial/data_diversity_revision_20261113/reachability_v9_20261114/summary.json'
    assert json.loads(reach.read_text())['passed']
    # Whole batch selected before any request; independent approval, causal and
    # incomplete-recovery conditions, fixed parameters across all four.
    selected=selected_override or ['diversity_train_04','diversity_train_03','diversity_train_21','diversity_train_29']
    import xml.etree.ElementTree as ET
    regression=ROOT/'artifacts/industrial/data_diversity_revision_20261113/approval_fact_regression_v2_20261114.xml'
    suites=list(ET.parse(regression).getroot())
    assert suites and all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in suites)
    files=pilot.source_hashes();files[str(Path(__file__).resolve())]=pilot.fh(__file__)
    files[str(regression)]=pilot.fh(regression)
    for name in ['malformed_feedback_tests_20261114.xml','malformed_halt_tests_20261114.xml','scoped_feedback_tests_20261114.xml']:
        proof=ROOT/'artifacts/industrial/data_diversity_revision_20261113'/name
        evidence=list(ET.parse(proof).getroot())
        assert evidence and all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in evidence)
        files[str(proof)]=pilot.fh(proof)
    for name in ['pre_broad_regression_v6_20261114.xml','delay_and_review_regression_v3_20261114.xml']:
        proof=ROOT/'artifacts/industrial/data_diversity_revision_20261113'/name
        assert all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in ET.parse(proof).getroot())
        files[str(proof)]=pilot.fh(proof)
    protection=ROOT/'artifacts/industrial/data_diversity_revision_20261113/split_protection_v1_20261114/report.json'
    allowed=json.loads(protection.read_text())['allowed_task_ids']
    assert set(selected)<=set(allowed),'Held-out mechanisms are engineering/capacity fixtures, not teacher training collection.'
    files[str(protection)]=pilot.fh(protection)
    owned=ROOT/'artifacts/industrial/data_diversity_revision_20261113/owned_progress_regression_v4_20261114.xml'
    assert all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in ET.parse(owned).getroot())
    files[str(owned)]=pilot.fh(owned)
    feedback=ROOT/'artifacts/industrial/data_diversity_revision_20261113/discriminated_feedback_regression_v1_20261114.xml'
    assert all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in ET.parse(feedback).getroot())
    files[str(feedback)]=pilot.fh(feedback)
    own_wait=ROOT/'artifacts/industrial/data_diversity_revision_20261113/own_wait_regression_v6_20261114.xml'
    assert all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in ET.parse(own_wait).getroot())
    files[str(own_wait)]=pilot.fh(own_wait)
    files[str(budget)]=pilot.fh(budget)
    for n in ['public.jsonl','private.jsonl','manifest.json','coverage_matrix.json']:files[str(dataset/n)]=pilot.fh(dataset/n)
    files[str(reach)]=pilot.fh(reach)
    pilot.write(out/'selection.json',{'status':'frozen_before_requests','task_ids':selected,'scope':'predeclared heldout-protected training diversity collection; not official 17-task protocol acceptance','continue_quality_failures':continue_quality_failures,'max_calls_per_task':limits['api_calls'],'task_tokens':limits['input_plus_output_tokens'],'coordinator_max_tokens':4096,'expert_max_tokens':8192,'coordinator_reasoning':'low','per_case_budget_extension':False,'data_admission':False,'automatic_retry':False})
    transition=ROOT/'artifacts/industrial/data_diversity_revision_20261113/next_transition_tests_v2_20261114.xml'
    proof=ET.parse(transition).getroot()
    assert all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in proof)
    files[str(transition)]=pilot.fh(transition)
    for name in ['reachability_v9_20261114/summary.json','short_reachability_v7_20261114/summary.json','pre_broad_regression_v6_20261114.xml']:
        proof=ROOT/'artifacts/industrial/data_diversity_revision_20261113'/name
        if name.endswith('.json'):
            value=json.loads(proof.read_text());assert value['passed_cases']==value['cases']==30
        else:
            assert all(int(x.get('failures','0'))==0 and int(x.get('errors','0'))==0 for x in ET.parse(proof).getroot())
        files[str(proof)]=pilot.fh(proof)
    bundle=out/'source_bundle'
    for n,h in files.items():
        src=Path(n);dst=bundle/src.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst);assert pilot.fh(dst)==h
    cases=[]
    for i,tid in enumerate(selected,1):
        directory=out/f'case_{i:02d}'
        pilot.prepare(directory,run_id=f'env_diversity_teacher_{hashlib.sha256(str(out).encode()).hexdigest()[:8]}_{i:02d}',case_id=tid,budget_path=budget,dataset_path=dataset,allow_workorder=True,bounded_model_recovery=True)
        cases.append({'directory':directory.name,'plan_sha256':pilot.fh(directory/'plan.json')})
    pilot.write(out/'protocol.json',{'files':files,'selection_sha256':pilot.fh(out/'selection.json'),'cases':cases,'accepted':False})
    return {'prepared_cases':len(cases),'requests_sent':0}


def execute(out):
    protocol=json.loads((out/'protocol.json').read_text())
    selection=json.loads((out/'selection.json').read_text())
    assert pilot.fh(out/'selection.json')==protocol['selection_sha256']
    for n,h in protocol['files'].items():assert pilot.fh(n)==h,n
    results=[];stop=None
    for case in protocol['cases']:
        directory=out/case['directory'];assert pilot.fh(directory/'plan.json')==case['plan_sha256']
        plan=json.loads((directory/'plan.json').read_text())
        if (directory/'summary.json').exists():summary=json.loads((directory/'summary.json').read_text())
        else:
            try:summary=pilot.execute(directory)
            except Exception as e:
                stop={'case':case['directory'],'type':type(e).__name__,'message':str(e)[:500]};break
        bundle=read_run(plan['run_id']);score=score_run(bundle,plan['private'])
        if plan['private'].get('synthetic_boundary_after_approval'):
            score['checks']['post_boundary_actions']=audit_boundary_trace(bundle['trace'],plan['private']['synthetic_boundary_after_approval']['kind'])['passed']
            score['success']=all(score['checks'].values())
        rejected=[{'kind':t['kind'],'reason':str(t.get('error',t.get('result','')))[:250]} for t in bundle['trace'] if t.get('kind') in {'action_rejected','tool_rejected','expert_result_rejected'}]
        item={'task_id':plan['public']['task_id'],'summary':summary,'score':score,'rejections':rejected,'data_accepted':False}
        pilot.write(directory/'verdict.json',item);results.append(item)
        print(json.dumps({'case':case['directory'],'task_id':item['task_id'],'score_success':score['success'],'provider_error':summary.get('error'),'rejections':len(rejected)},ensure_ascii=False),flush=True)
        if summary.get('error') or summary.get('provider_failures') or (not score['success'] and not selection.get('continue_quality_failures')):
            stop={'case':case['directory'],'reason':'stop_on_failed_pilot_preserve_all_evidence_no_retry'};break
    report={'status':'stopped_requires_review' if stop else 'collection_finished_requires_semantic_review','results':results,'stop':stop,'data_accepted':False,'sft_started':False}
    pilot.write(out/'report.json',report);return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','execute']);p.add_argument('output',type=Path);p.add_argument('--dataset',type=Path);p.add_argument('--tasks',nargs='+');p.add_argument('--budget',type=Path);p.add_argument('--continue-quality-failures',action='store_true');a=p.parse_args();print(json.dumps(prepare(a.output.resolve(),a.dataset,a.tasks,a.budget,a.continue_quality_failures) if a.mode=='prepare' else execute(a.output.resolve()),ensure_ascii=False))
