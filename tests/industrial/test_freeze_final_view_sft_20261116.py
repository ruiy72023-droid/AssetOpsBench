import importlib.util
import json
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('final_sft',Path(__file__).resolve().parents[2]/'scripts/industrial/freeze_final_view_sft_20261116.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def base(tmp_path,**delta):
    ready=tmp_path/'ready.json';ready.write_text('{}')
    plan={'evaluation_protocol_sha256':'fixed','common_budget_report':str(ready),'frozen_files':{},
        'scope':'original_full_dev42','split':'dev','cases':[{'public':{'task_id':str(i)},'run_id':str(i)} for i in range(42)]}
    pp=tmp_path/'plan.json';pp.write_text(json.dumps(plan))
    results=[]
    for i in range(42):
        directory=tmp_path/('case_%02d'%(i+1));directory.mkdir()
        raw=directory/'raw.json';raw.write_text(json.dumps({'synthetic_unit_fixture':True,'case':i}))
        result={'task_id':str(i),'run_id':str(i),'raw_sha256':m.sha(raw),'success':False,'error':None,'provider_failures':[],'inflight':0,'budget':{'unknown_usage_calls':0}}
        (directory/'result.json').write_text(json.dumps(result));results.append(result)
    summary={'status':'completed_original_dev42','model_kind':'untrained_base','model':'Qwen3-4B:base','revision':m.REVISION,
        'n':42,'test_tasks_evaluated':0,'results':results,'plan_sha256':m.sha(pp),'evaluation_protocol_sha256':'fixed','success_count':0,**delta}
    p=tmp_path/'summary.json';p.write_text(json.dumps(summary));return p,ready


def test_zero_success_base_does_not_block_formal_comparison(tmp_path):
    p,ready=base(tmp_path);r,_=m.require_complete_base(p,ready);assert r['success_count']==0


@pytest.mark.parametrize('delta',[{'n':41},{'test_tasks_evaluated':1},{'model_kind':'sft_adapter'},{'revision':'another_revision'}])
def test_incomplete_leaked_or_wrong_model_base_is_not_accepted(tmp_path,delta):
    p,ready=base(tmp_path,**delta)
    with pytest.raises(AssertionError):m.require_complete_base(p,ready)


def test_unknown_usage_or_mutated_source_prevents_acceptance(tmp_path):
    p,ready=base(tmp_path);d=json.loads(p.read_text());d['results'][0]['budget']['unknown_usage_calls']=1;p.write_text(json.dumps(d))
    with pytest.raises(AssertionError):m.require_complete_base(p,ready)


@pytest.mark.parametrize('kind',['raw_changed','task_changed','false_success_count'])
def test_base_must_match_actual_raw_results_and_complete_frozen_task_order(tmp_path,kind):
    p,ready=base(tmp_path)
    if kind=='raw_changed':(tmp_path/'case_01/raw.json').write_text('{}')
    else:
        d=json.loads(p.read_text())
        if kind=='task_changed':d['results'][0]['task_id']='replacement'
        else:d['success_count']=1
        p.write_text(json.dumps(d))
    with pytest.raises(AssertionError):m.require_complete_base(p,ready)
