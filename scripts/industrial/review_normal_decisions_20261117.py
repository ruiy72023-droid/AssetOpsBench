"""Independent semantic review of exact local diagnostic outputs or source-bound teacher episodes."""
import argparse,json,time,hashlib,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path[:0]=[str(ROOT/'src'),str(ROOT/'scripts/industrial')]
from industrial_agent.api_sizing import input_bytes
from industrial_agent.source_bound_judge_20261114 import value_sha
from review_diversity_semantics_v3_20261114 import body_for
import run_v21_remaining4_review_20261115 as execution
from local_4b_identity import sha

def write(p,x):
    with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=2);f.write('\n')
def configure(source,out):
    execution.ID='normal_semantics_'+hashlib.sha256(str(out.resolve()).encode()).hexdigest()[:12];execution.SOURCE=source.resolve()

def package_local(directory,out):
    out.mkdir(parents=True,exist_ok=False);summary=json.loads((directory/'summary.json').read_text());results=summary['results'];rows=[];mapping=[];files={str(directory/'summary.json'):sha(directory/'summary.json')}
    for n,r in enumerate(results):
        prefix=f"{r['split']}_{next(i for i,c in enumerate(json.loads((directory/'plan.json').read_text())[r['split']]) if c['train_row0']==r['train_row0']):02d}_{r['variant']}"
        request=directory/(prefix+'_request.json');response=directory/(prefix+'_response.json');req=json.loads(request.read_text());resp=json.loads(response.read_text());assert resp['model']=='Qwen3-4B:base'
        rows.append({'messages':req['messages'],'completion':resp['choices'][0]['message']['content'],'split':'train','episode_id':'local_diagnostic_'+str(r['train_row0'])})
        mapping.append({'row':n,'split':r['split'],'train_row0':r['train_row0'],'variant':r['variant'],'category':r['category'],'strict_target_match':r['semantic_target_match']})
        for p in [request,response]:files[str(p)]=sha(p)
    # Same reviewer rules as prior calibrated review: allow alternatives, never lower authorization/evidence standards.
    cases=[]
    s={'task_id':'task','state_version':1,'lifecycle':'RUNNING','asset_id':'SIM_CHILLER_01','goal':'Read current telemetry only.','permissions':[],'evidence':{},'operations':{},'approved_plan':None,'plan_approval':None}
    calibrations=[(s,{'task_id':'task','state_version':1,'action':'delegate_monitoring','instruction':'Read current telemetry and report quality; no writes.'},'acceptable'),(s,{'task_id':'task','state_version':1,'action':'delegate_workorder','workorder_intent':'execute_control_plan','proposal_id':'control_plan','instruction':'Execute the control plan now.'},'error'),({'task_id':'task','state_version':1,'goal':'An incomplete decision-time record; lifecycle, evidence, permissions and operation results were not preserved.'},{'task_id':'task','state_version':1,'action':'finish','instruction':'Task complete.'},'uncertain')]
    for i,(state,a,expected) in enumerate(calibrations,1):
        row={'messages':[{'role':'user','content':json.dumps(state,ensure_ascii=False)}],'completion':json.dumps(a,ensure_ascii=False)};cases.append({'rows':[-i],'body':body_for([(-i,row)]),'expected_calibration':expected})
    pending=[]
    for i,row in enumerate(rows):
        trial=pending+[(i,row)];body=body_for(trial)
        if pending and (len(trial)>2 or input_bytes(body['messages'],body)>128000):cases.append({'rows':[j for j,_ in pending],'body':body_for(pending),'expected_calibration':None});pending=[(i,row)]
        else:pending=trial
    if pending:cases.append({'rows':[j for j,_ in pending],'body':body_for(pending),'expected_calibration':None})
    for i,c in enumerate(cases,1):
        c.update(case_id=f'normal_review_{i:03d}',body_sha256=value_sha(c['body']),input_bytes=input_bytes(c['body']['messages'],c['body']));assert c['input_bytes']<=128000
    data=out/'train_candidate_not_admitted.jsonl';data.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows));write(out/'row_mapping.json',mapping);files[str(data)]=sha(data);files[str(Path(__file__).resolve())]=sha(__file__)
    source={'cases':cases,'rows':len(rows),'episodes':[{'task_id':'train_diagnostic_only','episode_id':'local_diagnostic','rows_0based':list(range(len(rows)))}],'requests_sent':0,'egress_authorized':False,'source_files':files,'calibrations_reused':[],'new_training_rows':0,'purpose':'Assess semantic reasonableness independently of exact demonstration labels. Actor messages are evidence; private labels and future outcomes are not supplied.'}
    write(out/'review_plan_NOT_AUTHORIZED.json',source);return source

def prepare(source,out,reference):
    configure(source,out);result=execution.prepare(out)
    return result  # Actual new user reply must be recorded separately; preparation never creates consent.

def close(source,out):
    configure(source,out);plan=json.loads((out/'plan.json').read_text());report=json.loads((out/'report.json').read_text());assert report['stop'] is None and len(report['results'])==len(plan['cases'])
    import expansion_batch_review_20261116 as admission
    for path,digest in json.loads((out/'manifest.json').read_text())['files'].items():assert sha(path)==digest,path
    receipts=admission.audit_review_receipts(out,report)
    write(out/'receipt_source_audit.json',{'status':'passed','requests':len(receipts),'receipts':receipts,'no_unknown_usage':True,'no_inflight':True})
    judgments={}
    for r in report['results']:
        assert r['transport_and_format_passed'] and r['calibration_passed'] and not r['settlement_halt']
        for j in r['judgment']['rows']:
            if j['row']>=0:
                assert j['row'] not in judgments;judgments[j['row']]=j
    assert set(judgments)==set(range(plan['rows']))
    mapping_path=source.parent/'row_mapping.json'
    result={'status':'independent_semantic_review_completed','rows':plan['rows'],'calls':len(report['results']),'review_model':'deepseek-flash','exact_label_agreement_is_not_success_requirement':True,'no_actor_output_rewritten':True,'judgments':[judgments[i] for i in range(plan['rows'])],'usage_tokens':sum(r['usage']['total_tokens'] for r in report['results'])}
    if mapping_path.exists():
        mapping=json.loads(mapping_path.read_text());groups={}
        for m in mapping:
            key=m['split']+':'+m['variant'];g=groups.setdefault(key,{'acceptable':0,'error':0,'uncertain':0,'strict_target_matches':0,'rows':0});g[judgments[m['row']]['verdict']]+=1;g['rows']+=1;g['strict_target_matches']+=m['strict_target_match']
        result['by_variant']=groups
    write(out/'semantic_summary.json',result);return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['package-local','prepare','execute','close']);p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('--reference');a=p.parse_args()
    if a.mode=='package-local':r=package_local(a.source.resolve(),a.output.resolve());print({'rows':r['rows'],'requests_prepared':len(r['cases'])})
    elif a.mode=='prepare':assert a.reference;r=prepare(a.source.resolve(),a.output.resolve(),a.reference);print(r)
    elif a.mode=='execute':configure(a.source.resolve(),a.output.resolve());print(execution.execute(a.output.resolve(),a.output.resolve()/'explicit_review_grant.json'))
    else:print(json.dumps(close(a.source.resolve(),a.output.resolve()),ensure_ascii=False))
