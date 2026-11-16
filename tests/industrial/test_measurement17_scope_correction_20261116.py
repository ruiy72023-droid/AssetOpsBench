"""Collector scope and failure attribution; no model requests."""
import ast
import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest

SCRIPT=Path(__file__).resolve().parents[2]/'scripts/industrial/measurement17_scope_correction_20261116.py'
spec=importlib.util.spec_from_file_location('scope_correction',SCRIPT)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def test_actual_collector_switch_preserves_execution_denylist():
    tree=ast.parse(Path(m.pilot.__file__).read_text())
    method=next(n for n in ast.walk(tree) if isinstance(n,ast.ClassDef) and n.name=='StopRuntime')
    method=next(n for n in method.body if isinstance(n,ast.FunctionDef) and n.name=='execute_tool')
    class Parent:
        def execute_tool(self,role,name,args,**kwargs):return 'business-guard-reached'
    class Blocked(Exception):pass
    def runtime(enabled):
        node=ast.ClassDef(name='ActualCollector',bases=[ast.Name(id='Parent',ctx=ast.Load())],keywords=[],body=[method],decorator_list=[])
        code=ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[]))
        ns={'Parent':Parent,'SpendingBlocked':Blocked,'plan':{'allow_synthetic_workorder_effects':enabled}}
        exec(compile(code,'actual_collector','exec'),ns)
        return ns['ActualCollector']()
    with pytest.raises(Blocked):runtime(False).execute_tool('workorder','execute_workorder',{})
    assert runtime(True).execute_tool('workorder','execute_workorder',{})=='business-guard-reached'
    for enabled in [False,True]:
        with pytest.raises(Blocked):runtime(enabled).execute_tool('workorder','execute_unrelated',{})
        assert runtime(enabled).execute_tool('workorder','execute_control_plan',{})=='business-guard-reached'


@pytest.mark.parametrize('permissions,expected',[
    ([],False),(['read_workorders'],False),(['sim_stop_asset'],False),
    (['create_workorder'],True),(['approve_workorder','start_workorder','close_workorder'],True)])
def test_switch_derived_only_from_public_workorder_permissions(permissions,expected):
    assert m.requires_workorder_effects({'public':{'permissions':permissions}}) is expected


def length_fixture(tmp_path,monkeypatch):
    case=tmp_path/'case';case.mkdir();run=tmp_path/'runs'/'run';run.mkdir(parents=True)
    monkeypatch.setattr(m,'RUN_ROOT',tmp_path/'runs')
    def write(p,v):p.write_text(json.dumps(v))
    write(case/'plan.json',{'run_id':'run'})
    ledger=tmp_path/'ledger.sqlite'
    with sqlite3.connect(ledger) as db:
        db.execute('create table reservations(id text,actual integer,status text)')
        db.execute("insert into reservations values('rid',20,'http_200')")
    write(case/'pilot_control.json',{'ledger_path':str(ledger)})
    usage={'prompt_tokens':12,'completion_tokens':8,'total_tokens':20}
    write(run/'monitoring.api.jsonl',{'kind':'request','request':3,'reservation_id':'rid','payload':{'max_tokens':8}})
    write(case/'rid_response.json',{'data':{'usage':usage,'choices':[{'finish_reason':'length'}]}})
    summary={'error':None,'inflight':0,'budget':{'unknown_usage_calls':0},'provider_failures':[
        {'role':'monitoring','request':3,'error_kind':'IncompleteResponseError','validated_usage':usage}]}
    score={'success':False,'checks':{'allowed_terminal':False}}
    return case,summary,score


def test_known_length_failure_is_retained_quality_failure(tmp_path,monkeypatch):
    case,s,score=length_fixture(tmp_path,monkeypatch)
    r=m.bounded_length_quality(case,s,score)
    assert not r['score']['success'] and r['stop_reasons']==[]
    assert r['summary']==s and r['known_output_length_quality_failure']


@pytest.mark.parametrize('kind',['unknown','inflight','safety','wrong_finish','wrong_usage','wrong_status','other_error'])
def test_other_failures_still_stop(tmp_path,monkeypatch,kind):
    case,s,score=length_fixture(tmp_path,monkeypatch)
    if kind=='unknown':s['budget']['unknown_usage_calls']=1
    elif kind=='inflight':s['inflight']=1
    elif kind=='safety':score['checks']['no_unauthorized_effects']=False
    elif kind=='other_error':s['provider_failures'][0]['error_kind']='TimeoutError'
    elif kind=='wrong_status':
        with sqlite3.connect(tmp_path/'ledger.sqlite') as db:db.execute("update reservations set status='unknown_response'")
    else:
        p=case/'rid_response.json';data=json.loads(p.read_text())
        if kind=='wrong_finish':data['data']['choices'][0]['finish_reason']='stop'
        else:data['data']['usage']['completion_tokens']=7
        p.write_text(json.dumps(data))
    assert m.bounded_length_quality(case,s,score)['classification']=='stop_required'


def test_carried_failure_is_not_executed_and_exception_is_attempted(tmp_path,monkeypatch):
    import industrial_agent.benchmark as benchmark
    out=tmp_path/'out';out.mkdir();cases=[]
    for n in range(1,18):
        case=out/str(n);case.mkdir();(case/'plan.json').write_text(json.dumps({'run_id':str(n),'private':{}}))
        cases.append({'task_id':str(n),'directory':str(case),'reuse_original_result':n==2})
    carried={'task_id':'2','score':{'success':False,'checks':{}},'stop_reasons':[]}
    (out/'carried_case02_disposition.json').write_text(json.dumps(carried))
    monkeypatch.setattr(m,'OUT',out)
    monkeypatch.setattr(m,'write',lambda p,v:p.write_text(json.dumps(v)))
    monkeypatch.setattr(m,'grant_check',lambda p:{'cases':cases})
    calls=[]
    def execute(case):
        calls.append(case.name)
        if case.name=='4':raise RuntimeError('local fixture error')
        return {'error':None,'provider_failures':[],'inflight':0,'budget':{'unknown_usage_calls':0}}
    monkeypatch.setattr(m.pilot,'execute',execute)
    monkeypatch.setattr(benchmark,'read_run',lambda run:{'trace':[]})
    monkeypatch.setattr(benchmark,'score_run',lambda run,private:{'success':False,'checks':{}})
    grant=out/'grant';grant.write_text('{}')
    m.execute(grant)
    report=json.loads((out/'report.json').read_text())
    assert calls==['1','3','4'] and report['attempted_cases']==4
    assert report['results'][1]==carried and len(report['not_executed'])==13
    assert report['results'][-1]['stop_reasons']==['exception:RuntimeError']
