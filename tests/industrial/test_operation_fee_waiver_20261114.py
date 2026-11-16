import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/industrial'))
from operation_fee_waiver_20261114 import reserve, settle, sha, value_sha
from industrial_agent.spending import SpendingBlocked


def setup(tmp_path):
    root = tmp_path / 'operation'; root.mkdir()
    proof = {'schema':'current_operation_accounting_only_v1', 'user_authorized':True,
             'operation_id':'test', 'operation_root':str(root), 'task_ids':['short_train_06']}
    waiver = root / 'waiver.json'; waiver.write_text(json.dumps(proof))
    plan = {'run_id':'test_run', 'task_scope':'task_scope', 'public':{'task_id':'short_train_06'},
            'models':{'coordinator':'glm-5.3'}}
    plan_path = root / 'plan.json'; plan_path.write_text(json.dumps(plan))
    ledger = tmp_path / 'ledger.sqlite'
    with sqlite3.connect(ledger) as db:
        db.execute('create table reservations(id text primary key,batch text,reserved integer,actual integer,status text)')
        db.execute("insert into reservations values ('old','batch',20,18,'http_200')")
        db.execute('create table request_identities(batch text,scope text,identity text,reservation_id text)')
        db.execute('create table contract_probe_attempts(plan text,case_id text,reservation_id text)')
        db.execute('create table halted_batches(batch text,reason text)')
        db.execute("insert into halted_batches values ('batch','historical_fee_halt')")
    cfg = {'batch_id':'batch', 'ledger_path':str(ledger), 'receipt_directory':str(tmp_path/'receipts'),
           'paid_api_enabled':False, 'batch_token_limit':0, 'max_calls':0,
           'operation_plan':str(plan_path), 'operation_fee_waiver':{'path':str(waiver), 'sha256':sha(waiver)}}
    probe = {'plan_sha256':hashlib.sha256(json.dumps(plan,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
             'case_id':'coordinator_1', 'max_calls':0, 'reservation_limit':0}
    return cfg, probe


def request(cfg, probe, **kwargs):
    return reserve(cfg, 'glm-5.3', 100, 8, [], {'max_tokens':8},
                   purpose='bounded_boundary_budget_pilot',
                   request_scope='/opt/industrial-runtime/runs/test_run/coordinator.api.jsonl',
                   task_scope='task_scope', probe=probe, **kwargs)


def test_current_fees_disabled_but_usage_and_history_preserved(tmp_path):
    cfg, probe = setup(tmp_path)
    saved = request(cfg, probe)
    usage = {'prompt_tokens':5, 'completion_tokens':2, 'total_tokens':7}
    assert settle(saved, usage, 200)['halt_reason'] is None
    with sqlite3.connect(cfg['ledger_path']) as db:
        assert db.execute("select reserved,actual,status from reservations where id='old'").fetchone() == (20,18,'http_200')
        assert db.execute('select reason from halted_batches').fetchone() == ('historical_fee_halt',)
        assert db.execute('select actual,status from reservations where id=?',(saved['id'],)).fetchone() == (7,'http_200')
        assert json.loads(db.execute('select usage_json from operation_accounting').fetchone()[0]) == usage
    assert len(list(Path(cfg['receipt_directory']).glob('*.json'))) == 3


def test_fee_waiver_does_not_permit_repeated_request(tmp_path):
    cfg, probe = setup(tmp_path); saved = request(cfg, probe)
    settle(saved, {'total_tokens':1,'completion_tokens':1},200)
    with pytest.raises(SpendingBlocked,match='already attempted'):
        request(cfg, probe)


def test_waiver_cannot_extend_to_another_task_or_closed_operation(tmp_path):
    cfg, probe = setup(tmp_path)
    Path(cfg['operation_plan']).write_text('{}')
    with pytest.raises(SpendingBlocked,match='frozen plan'):
        request(cfg, probe)
    Path(cfg['operation_plan']).parent.joinpath('OPERATION_CLOSED.json').write_text('{}')
    with pytest.raises(SpendingBlocked,match='already closed'):
        request(cfg, probe)


def test_missing_changed_waiver_cannot_activate_accounting_lane(tmp_path):
    cfg, probe = setup(tmp_path)
    cfg['operation_fee_waiver']['sha256'] = 'changed'
    with pytest.raises(SpendingBlocked,match='missing or changed'):
        request(cfg, probe)


def test_review_waiver_binds_exact_body_without_requiring_new_calibration(tmp_path):
    cfg, _ = setup(tmp_path)
    body = {'model':'deepseek-flash','messages':[],'max_tokens':8192}
    plan = {'cases':[{'case_id':'review_1','body_sha256':value_sha(body)}]}
    Path(cfg['operation_plan']).write_text(json.dumps(plan))
    probe = {'plan_sha256':value_sha(plan),'case_id':'review_1','max_calls':0,'reservation_limit':0}
    args = dict(purpose='source_bound_semantic_review_20261114',
                request_scope=str(Path(cfg['operation_plan']).parent/'review.api.jsonl'),probe=probe)
    saved = reserve(cfg,'deepseek-flash',100,8192,[],body,**args)
    settle(saved,{'total_tokens':2,'completion_tokens':1},200)
    with pytest.raises(SpendingBlocked,match='frozen selection'):
        reserve(cfg,'deepseek-flash',100,8192,[],{**body,'max_tokens':100},**args)
