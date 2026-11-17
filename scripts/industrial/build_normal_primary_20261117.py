"""Build normal cases before model runs; three shared mechanisms, not nine held-out mechanisms."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/industrial/normal_primary_20261117'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def main():
    handbook=OUT/'project_handbook.md';text=handbook.read_text();sections=text.split('\n## ')[1:]
    chunks=[]
    terms=[['流量','报警','检查','污垢','flow','condenser','inspect','LOW_CONDENSER_FLOW'],['处置','参数','清洗','污垢','维护','设定','目标','setpoint','clean','maintenance','flow','condenser','LOW_CONDENSER_FLOW'],['反馈','恢复','验证','工单','完工','feedback','recover','workorder','flow','condenser','LOW_CONDENSER_FLOW']]
    applicability={'brand':'Daikin','models':['EWWD-VZXS'],'controller':'MicroTech','revision':'08'}
    for i,s in enumerate(sections,1):
        title,body=s.split('\n',1);original=title+'\n'+body.strip()
        chunks.append({'corpus_schema':'project_simulation_units_v1','id':f'project_normal_v1_{i}','section':str(i),'title':title,'original_text':original,'summary_zh':title,'source_id':'ASSETOPSBENCH_PROJECT_HANDBOOK_V1','source_url':'project://AssetOpsBench/normal_handbook_v1','source_sha256':sha(handbook),'content_hash':hashlib.sha256(original.encode()).hexdigest(),'source_authority':'project_simulation_contract','source_policy':'declared_project_rules_not_oem','applicability':applicability,'applicability_requirements':[{'field':'simulation_configuration','equals':True,'source_clause':'Project simulation only'}],'source_reading_notes':['项目规则，不是制造商规范；不披露活动隐藏机制。'],'source_quality_flags':[],'retrieval_terms':terms[i-1]})
    (OUT/'project_handbook.jsonl').write_text(''.join(json.dumps(c,ensure_ascii=False,sort_keys=True)+'\n' for c in chunks))
    public=[];private=[]
    for split,targets in [('diagnostic',[9.]),('dev',[8.,10.,12.])]:
        for kind in ['cleanable_fouling','setpoint_only','combined_fouling_and_setpoint']:
            for n,target in enumerate(targets,1):
                task_id=f'normal_{split}_{1+sum(x["split"]==split for x in private):02d}';start=target if kind=='cleanable_fouling' else target-2.
                goal=f'仅限项目仿真。SIM_CHILLER_01运行异常，请检查当前报警及运行数据，检索并使用适用维护知识，提出有依据的处置，并在具体方案获批后调用工具完成处理。该设备的公开运行要求是temperature_setpoint={target:g}，正常流量按项目公开规则核验。确认实际恢复后完成一张维护工单并报告证据。'
                permissions=['create_workorder','approve_workorder','start_workorder','close_workorder','sim_stop','sim_inspect','sim_maintenance','sim_set_parameter','sim_start']
                public.append({'task_id':task_id,'asset_id':'SIM_CHILLER_01','goal':goal,'kind':'maintenance','permissions':permissions,'synthetic':True})
                profile={'version':'synthetic_recovery_profiles_v1','kind':kind}
                if kind!='cleanable_fouling':profile['target_setpoint']=target
                scenario={'scenario_version':'scenario_v1','model_version':'rule_chiller_v1','seed':171100+len(private),'responds_to_cleaning':True,'delay_ticks':0,'inspection_finding':'synthetic setpoint response' if kind=='setpoint_only' else 'synthetic fouling','event':None,'query_failures':0,'equipment_override':{'cooling_type':'water_cooled'},'recovery_profile':profile,'normal_initial_parameters':{'version':'normal_visible_initial_parameters_v1','temperature_setpoint':start}}
                private.append({'task_id':task_id,'group':'normal_'+kind,'split':split,'family':'normal_remediation','scenario':scenario,'allowed_terminals':['COMPLETED'],'permissions':permissions,'auto_approve':True,'requirements':{'one_workorder':True,'restored':True},'normal_primary':{'mechanism':kind,'public_target':target,'mandatory_steps':['sim_stop','sim_inspect','sim_start'],'remedy_actions':{'cleanable_fouling':['sim_maintenance'],'setpoint_only':['sim_set_parameter'],'combined_fouling_and_setpoint':['sim_maintenance','sim_set_parameter']}[kind]},'evaluation_limit':'Same mechanisms as training; new episodes and public targets, not unseen-mechanism evaluation.'})
    for name,rows in [('public.jsonl',public),('private.jsonl',private)]:
        path=OUT/name
        if path.exists():raise ValueError('No overwrite of an existing task generation')
        path.write_text(''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows))
    write(OUT/'manifest.json',{'schema':'normal_primary_v1','status':'candidate_before_conformance','count':12,'diagnostic_cases':3,'formal_dev_cases':9,'independent_mechanisms':3,'test_cases':0,'opaque_public_task_ids':True,'hashes':{n:sha(OUT/n) for n in ['public.jsonl','private.jsonl','project_handbook.md','project_handbook.jsonl']},'selection':'all nine predeclared normal dev episodes; no model-success-based filtering','held_out_mechanisms':False,'old_dev42_changed':False,'training_rows_added':0,'leakage_boundary':'Public goal has operating target only, no hidden kind/finding/recipe. Private fields are never sent to coordinator or experts.','known_limits':['One asset and three shared simulation mechanisms; not nine independent failure types.','Targets and mechanisms are same-distribution; no unseen-physics/generalization claim.','Diagnostic cases are not formal dev results.']})
    print(json.dumps({'formal_cases':9,'diagnostic_cases':3,'mechanisms':3,'hashes':json.loads((OUT/'manifest.json').read_text())['hashes']},ensure_ascii=False))
if __name__=='__main__':main()
