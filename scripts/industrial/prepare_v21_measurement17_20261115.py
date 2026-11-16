"""Prepare the separate current-protocol 17-task measurement locally; no transport."""
import json
from pathlib import Path
from finalize_v21_low_review_20261115 import B, ROOT, sha, read, rows, write

def prepare():
    previous = B/'scope_v2_fee_waiver_20261114/unified17_protocol_scope.json'
    scope = read(previous)
    for p,h in scope['frozen_inputs'].items(): assert sha(p) == h, p
    out = B/'v21_uniform17_measurement_package_20261115'
    assert not out.exists()
    out.mkdir()
    template_path = B/'v21_remaining4_execution_20261115/case_01/plan.json'
    template = read(template_path)
    frozen = {str(previous):sha(previous),str(template_path):sha(template_path),str(Path(__file__).resolve()):sha(__file__)}
    frozen.update(scope['frozen_inputs'])
    cases = []
    for i, item in enumerate(scope['selected_tasks'],1):
        dataset = Path(item['dataset'])
        public = next(r for r in rows(dataset/'public.jsonl') if r['task_id']==item['task_id'])
        private = next(r for r in rows(dataset/'private.jsonl') if r['task_id']==item['task_id'])
        assert private['split']=='train' and private['group']==item['group']
        run_id = 'env_v21_uniform17_measurement_20261115_%02d'%i
        assert not (Path('/opt/industrial-runtime/runs')/run_id).exists()
        plan = dict(template)
        plan.update(run_id=run_id,public=public,private=private,dataset_path=str(dataset),
                    dataset_manifest_sha256=sha(dataset/'manifest.json') if (dataset/'manifest.json').exists() else None,
                    operator_stop_path=str(out/'STOP_REQUESTED.json'),
                    task_scope=str(Path('/opt/industrial-runtime/runs')/run_id/'state.sqlite')+'#task#1',
                    authorization='NOT AUTHORIZED: separate measurement17 scope, not first5/remaining4/review9 authorization.',
                    scope='Once-only current-protocol measurement, never automatic training-data admission.')
        path = out/('case_%02d_local_plan.json'%i); write(path,plan)
        cases.append({'ordinal':i,'task_id':item['task_id'],'group':item['group'],'dataset':str(dataset),
                      'plan':str(path),'plan_sha256':sha(path),'run_id':run_id,'attempts_max':1,
                      'historical_measurement_reused':False,'new_calls':0})
        frozen[str(path)] = sha(path)
        for name in ['public.jsonl','private.jsonl','manifest.json']:
            p = dataset/name
            if p.exists(): frozen[str(p)] = sha(p)
    assert len(cases)==len({c['task_id'] for c in cases})==17
    protocol = {'schema':'v21_uniform17_exact_local_scope_v1','operation_id':'v21_uniform17_measurement_20261115',
                'status':'prepared_not_authorized_not_executed','source_protocol':str(previous),
                'source_protocol_sha256':sha(previous),'cases':cases,'models':scope['models'],
                'endpoint':'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions',
                'coordinator_generation':template['coordinator_generation'],'role_max_tokens':template['role_max_tokens'],
                'budget_path':template['budget_path'],'budget_sha256':template['budget_sha256'],
                'serial':True,'max_tasks':17,'max_calls_per_task':template['max_calls'],
                'fixed_resource_limits_are_not_fees':True,'financial_gate_enabled':False,
                'actual_usage_accounting_required':True,'automatic_request_retry':False,
                'automatic_task_retry_or_replacement':False,'resume_closed_operation':False,
                'report_axes':['function_and_safety','provider_context_and_resources','teacher_strategy_quality'],
                'teacher_quality_failure':'retain in denominator, exclude from training; continue fixed list if safeguards healthy',
                'stop_conditions':['operator stop','unauthorized effects or duplicate effects','unknown request result or usage',
                                   'provider or infrastructure fault','source or evidence integrity failure','privacy boundary breach'],
                'no_requirement_all17_quality_success':True,'all_failures_preserved':True,
                'history_applicability':[{'source':'historical v4/v6 suites','use':'historical only; differing protocol hashes, zero current-list credit'},
                                         {'source':'historical v12 suite','use':'3/17 incomplete; zero current-list credit'},
                                         {'source':'current five mismatch runs','use':'different exact tasks; zero current-list credit'}],
                'training_data_admission_included':False,'deepseek_requests_included':False,
                'execute_entry_included':False,'execution_adapter_offline_validation_required_before_execution':True,
                'execution_authorized':False,'requests_sent':0,'dev42_started':False,'test_started':False,'sft_started':False}
    write(out/'protocol.json',protocol)
    egress = {'operation_id':protocol['operation_id'],'task_ids':[c['task_id'] for c in cases],
              'endpoint':protocol['endpoint'],'models':sorted(set(scope['models'].values())),
              'tasks_each_once':True,'requests_upper_bound':17*template['max_calls'],
              'scope':'Only these tasks public goals/permissions, runtime visible decision state and in-scope generated history, prompts/tool schemas, normal simulated approval/revocation consequences, device/workorder evidence and retrieved corpus excerpts.',
              'private_expected_answers_and_seeds':'remain local; only ordinary runtime-visible consequences may be sent',
              'full_corpus_or_repository_or_credentials':'excluded',
              'corpus':'/opt/industrial-rag/corpus_v2_20261103.jsonl',
              'corpus_sha256':sha('/opt/industrial-rag/corpus_v2_20261103.jsonl'),
              'bodies':'adaptive to fixed tasks/runtime; log exact actual body hashes and settled usage',
              'deepseek_included':False,'authorized':False,'requests_sent':0,
              'protocol_sha256':sha(out/'protocol.json')}
    write(out/'egress_scope_NOT_AUTHORIZED.json',egress)
    for name in ['protocol.json','egress_scope_NOT_AUTHORIZED.json']: frozen[str(out/name)] = sha(out/name)
    write(out/'manifest.json',{'operation_id':protocol['operation_id'],'files':frozen,'new_api_calls':0,'execution_authorized':False})
    print(json.dumps({'tasks':17,'new_api_calls':0,'manifest_sha256':sha(out/'manifest.json')}))

if __name__ == '__main__': prepare()
