"""Review-only incident disposition. Keep Zhipu stopped and unknown usage NULL.

The user confirmed quota exhaustion with an account screenshot. Known, complete
HTTP200 episodes can be reviewed by the separately approved DeepSeek recipient.
No teacher execution mode, provider retry, ledger write or stop-file removal.
"""
import argparse
import contextlib
import json
from pathlib import Path
import sqlite3
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parent))
import expansion_durable_entry_20261116 as durable_entry
import run_expansion_campaign_20261116 as campaign
import expansion_batch_review_20261116 as driver

RID = 'dcefa05bdc724d429a6e4e1a524021a3'
INCIDENT = campaign.OUT / 'quota_incident_20261116'
DECISION = INCIDENT / 'decision.json'


def partition_usage(usage):
    known, unknown = [], []
    ids = set()
    for row in usage:
        rid = row['reservation_id']
        if rid in ids:
            raise ValueError('Repeated reservation')
        ids.add(rid)
        actual = row['actual']
        parsed = json.loads(row['usage_json']) if row['usage_json'] is not None else None
        if actual is None:
            if rid != RID or row['status'] != 'http_429' or parsed is not None:
                raise ValueError('Unrecognized unknown usage; stop review')
            unknown.append(row)
        else:
            if type(actual) is not int or actual < 0 or row['status'] != 'http_200' or not parsed or parsed['total_tokens'] != actual:
                raise ValueError('Known usage or settlement inconsistent')
            known.append(row)
    if len(unknown) != 1:
        raise ValueError('Expected exactly the documented unchanged 429')
    return known, unknown


import prepare_expansion_review_quota_20261116 as source

def verify_sources():
    # This is a read-only source check for the isolated review lane. The original
    # campaign.check continues to reject STOP_REQUESTED outside this context.
    manifest = campaign.read(campaign.OUT / 'manifest.json')
    for path, digest in manifest['files'].items():
        assert campaign.sha(path) == digest, path
    campaign.verify_policy(campaign.POLICY, manifest['files'][str(campaign.POLICY)], [c['task_id'] for c in manifest['cases']])
    assert not (campaign.OUT / 'OPERATION_CLOSED.json').exists()
    stop_path = campaign.OUT / 'STOP_REQUESTED.json'
    stop = campaign.read(stop_path)
    assert campaign.sha(stop['audit_path']) == stop['audit_sha256']
    audit = campaign.read(stop['audit_path'])
    assert audit['unknown_reservation_retained']['id'] == RID and audit['teacher_continuation_blocked']
    for path, digest in audit['source_files'].items():
        assert campaign.sha(path) == digest, path
    durable_entry.verify_observer()
    cfg = campaign.read(campaign.OUT / 'batch_04/diversity_train_27/pilot_control.json')
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0] == 0
        usage = [dict(row) for row in db.execute('SELECT o.*,r.actual,r.status FROM operation_accounting o JOIN reservations r ON r.id=o.reservation_id WHERE o.operation_id=?', (campaign.OP_ID,))]
        partition_usage(usage)
    manifest['files'][str(stop_path)] = campaign.sha(stop_path)
    manifest['files'][str(Path(stop['audit_path']))] = stop['audit_sha256']
    if DECISION.exists():
        decision = campaign.read(DECISION)
        for path, digest in decision['source_files'].items():
            assert campaign.sha(path) == digest, path
        manifest['files'].update(decision['source_files'])
        manifest['files'][str(DECISION)] = campaign.sha(DECISION)
    return manifest


def deny_teacher(*args, **kwargs):
    raise RuntimeError('Zhipu remains stopped; review-only operation')


@contextlib.contextmanager
def review_lane():
    old_check, old_execute, old_pilot = campaign.check, campaign.execute, campaign.pilot.execute
    old_source = driver.source
    campaign.check, campaign.execute, campaign.pilot.execute = verify_sources, deny_teacher, deny_teacher
    driver.source = source
    try:
        with durable_entry.installed_observer():
            yield
    finally:
        campaign.check, campaign.execute, campaign.pilot.execute = old_check, old_execute, old_pilot
        driver.source = old_source


def prepare():
    driver.check_review_consent(4)
    with review_lane():
        manifest = campaign.check()
        assert not DECISION.exists()
        INCIDENT.mkdir()
        paths = [Path(__file__).resolve(), Path(source.__file__).resolve(),
                 campaign.ROOT / 'tests/industrial/test_expansion_quota_review_20261116.py',
                 campaign.OUT.parent / 'quota_review_lane_tests.xml',
                 campaign.OUT / 'STOP_REQUESTED.json', campaign.OUT / 'interruption_resume_audit.json']
        driver.write_once(DECISION, {
            'status': 'quota_cause_confirmed_review_lane_isolated_teacher_still_stopped',
            'user_confirmation': 'User confirmed actual account limit with screenshot: five-hour remaining 0%, reset November16 19:07; weekly 55%.',
            'provider_http_status': 429, 'provider_code': '1308', 'reservation_id': RID,
            'actual_tokens': None, 'unknown_usage_retained': True, 'ledger_modified': False,
            'teacher_stop_retained': True, 'teacher_retry': False,
            'review_scope': 'batch04 complete source-audited short26 and diversity23 only; original exact35 DeepSeek approval',
            'transport': 'unchanged deepseek-flash endpoint and messages; frozen durability observer',
            'sft_or_measurement_credit': False,
            'source_files': {str(p): campaign.sha(p) for p in paths}})
        manifest = campaign.check()
        directory, out = driver.configure(4)
        report = campaign.read(directory / 'report.json')
        assert len(report['results']) == 5 and not report['not_executed']
        stops = [r for r in report['results'] if r['stop_reasons']]
        assert len(stops) == 1 and stops[0]['task_id'] == 'diversity_train_27'
        assert not stops[0]['score']['effect_counts'] and not stops[0]['score']['illegal_proposals']
        driver.write_once(directory / 'OPERATION_CLOSED.json', {'batch':4,'teacher_execution_closed':True,
            'teacher_stop_retained':True,'incident':str(DECISION),'automatic_retry':False,'time':time.time()})
        driver.write_once(directory / 'manifest.json', {'operation_id':campaign.OP_ID,'batch':4,
            'files':manifest['files'],'cases':[c for c in manifest['cases'] if c['batch']==4],
            'incident':str(DECISION),'campaign_manifest_sha256':campaign.sha(campaign.OUT/'manifest.json')})
        source.prepare()
        plan = campaign.read(driver.reviewer.SOURCE)
        assert {e['task_id'] for e in plan['episodes']} == {'short_train_26','diversity_train_23'}
        assert plan['rows'] == 25
        result = driver.reviewer.prepare(out)
        consent = driver.check_review_consent(4)
        grant = campaign.read(out/'approval_template_NOT_AUTHORIZED.json')
        grant.update(approved=True,expires_unix=consent['expires_unix'],
            user_instruction_reference=consent['user_reply_reference']+': '+consent['explicit_user_reply'],
            parent_grant_sha256=campaign.sha(driver.GRANT))
        driver.write_once(out/'explicit_review_grant.json',grant)
        return result


def close():
    old_write = driver.write_once
    def annotated(path, value):
        if path.name == 'review_and_coverage_closed.json':
            value.update(next_batch_decision='wait for Zhipu quota and separately recorded teacher incident disposition; no automatic continuation',
                teacher_continuation_blocked=True, unknown_teacher_usage_requests=1,
                quota_incident=str(DECISION))
        old_write(path,value)
    with review_lane():
        driver.write_once = annotated
        try:
            return driver.close(4)
        finally:
            driver.write_once = old_write


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['prepare','review','close'])
    args=parser.parse_args()
    if args.mode == 'prepare':
        result=prepare()
    elif args.mode == 'close':
        result=close()
    else:
        with review_lane():
            campaign.check()
            result=driver.execute_review(4)
    print(json.dumps(result,ensure_ascii=False),flush=True)
