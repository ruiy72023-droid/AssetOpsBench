import importlib.util
import json
from pathlib import Path

import pytest

spec=importlib.util.spec_from_file_location('paired_compare',Path(__file__).resolve().parents[2]/'scripts/industrial/compare_final_4b_dev_20261116.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def run(tmp_path,name,successes,protocol='same'):
    out=tmp_path/name;out.mkdir();rows=[]
    for i in range(42):
        d=out/('case_%02d'%(i+1));d.mkdir();(d/'raw.json').write_text('{}')
        ok=i in successes
        row={'task_id':str(i),'group':'group'+str(i%3),'success':ok,'failed_checks':[] if ok else ['allowed_terminal'],
             'checks':{'allowed_terminal':ok,'no_unauthorized_effects':True},'raw_sha256':m.sha(d/'raw.json'),
             'stop_reasons':[],'illegal_proposals':0,'gateway_or_dispatch_rejections':0,
             'budget':{'tokens':10},'lifecycle':'COMPLETED' if ok else 'FAILED_BLOCKED'}
        (d/'result.json').write_text(json.dumps(row));rows.append(row)
    plan={'evaluation_protocol_sha256':protocol,'scope':'original_full_dev42','frozen_files':{},
        'cases':[{'public':{'task_id':str(i)}} for i in range(42)]}
    pp=out/'plan.json';pp.write_text(json.dumps(plan))
    summary={'status':'completed_original_dev42','n':42,'split':'dev','test_tasks_evaluated':0,'plan_sha256':m.sha(pp),
        'evaluation_protocol_sha256':protocol,'results':rows,'success_count':len(successes),
        'model_kind':'untrained_base' if name=='base' else 'sft_adapter','revision':'pinned'}
    path=out/'summary.json';path.write_text(json.dumps(summary));return path


def test_paired_improvement_and_regression_do_not_disappear_in_overall_rate(tmp_path):
    b=run(tmp_path,'base',{0,1});s=run(tmp_path,'sft',{1,2})
    r=m.compare(b,s)
    assert r['success_delta']==0 and [x['task_id'] for x in r['improved']]==['2']
    assert [x['task_id'] for x in r['regressed']]==['0'] and len(r['unchanged'])==40
    assert sum(x['n'] for x in r['groups'].values())==42
    assert r['metrics']['base']['checks']['allowed_terminal']=={'passed':2,'required':42}


def test_different_protocol_cannot_be_used_as_an_sft_gain(tmp_path):
    b=run(tmp_path,'base',set());s=run(tmp_path,'sft',{1},'changed')
    with pytest.raises(AssertionError):m.compare(b,s)
