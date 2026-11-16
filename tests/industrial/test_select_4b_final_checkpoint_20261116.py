import importlib.util
import json
from pathlib import Path
import sys

import pytest

SCRIPT=Path(__file__).resolve().parents[2]/'scripts/industrial/select_4b_final_checkpoint_20261116.py'
spec=importlib.util.spec_from_file_location('final_select',SCRIPT)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


@pytest.mark.parametrize('infra',[False,True])
def test_selection_retains_cap_failure_and_leaves_method_scope_unfrozen(tmp_path,monkeypatch,infra):
    monkeypatch.setattr(m,'ROOT',tmp_path)
    persistent=tmp_path/'persistent_artifacts';persistent.mkdir()
    (tmp_path/'artifacts').symlink_to(persistent,target_is_directory=True)
    run=tmp_path/'formal';paths=[]
    experiment={'checkpoint_selection':{'candidates_global_steps':[599,1198],'rule':'fixed before training'},
        'evaluation_protocol_sha256':'protocol','formal_run_path':str(run),'experiment_id':'experiment'}
    monkeypatch.setattr(m,'require_formal_4b',lambda:experiment)
    monkeypatch.setattr(m,'version',lambda path:Path(path).parent.name)
    for step,success in [(599,10),(1198,12)]:
        directory=tmp_path/('dev'+str(step));directory.mkdir()
        adapter=tmp_path/('export'+str(step))/'adapter';adapter.mkdir(parents=True)
        checkpoint=run/'checkpoints'/('global_step_'+str(step))
        export={'status':'passed','diagnostic_only':False,'checkpoint':str(checkpoint),
            'adapter_policy_version':adapter.parent.name,'revision':m.REVISION}
        (adapter.parent/'export_report.json').write_text(json.dumps(export))
        plan={'model_kind':'sft_adapter','evaluation_protocol_sha256':'protocol',
            'adapter':str(adapter),'policy_version':adapter.parent.name,'frozen_files':{}}
        pp=directory/'plan.json';pp.write_text(json.dumps(plan))
        results=[{'task_id':str(i),'error':None,'provider_failures':[],'inflight':0,
            'budget':{'unknown_usage_calls':0},'gateway_or_dispatch_rejections':0,'stop_reasons':[]} for i in range(42)]
        results[0].update(provider_failures=[{'error_kind':'IncompleteResponseError'}],known_output_length_quality_failure=True)
        if infra:results[0]['stop_reasons']=['provider_failure_without_source']
        summary={'status':'completed_original_dev42','split':'dev','model_kind':'sft_adapter','n':42,
            'test_tasks_evaluated':0,'revision':m.REVISION,'evaluation_protocol_sha256':'protocol',
            'plan_sha256':m.sha(pp),'results':results,'success_count':success,'illegal_proposals':0,'tokens':100}
        path=directory/'summary.json';path.write_text(json.dumps(summary));paths.append(path)
    out=tmp_path/'artifacts/industrial/selection.json'
    monkeypatch.setattr(sys,'argv',[str(SCRIPT),'--dev',str(paths[0]),'--dev',str(paths[1]),'--output',str(out)])
    if infra:
        with pytest.raises(AssertionError):m.main()
    else:
        m.main();r=json.loads(out.read_text())
        assert r['selected']['step']==1198 and r['allowed_test_policy_versions']==[]
        assert r['final_method_scope_frozen'] is False and r['test_tasks_evaluated']==0
