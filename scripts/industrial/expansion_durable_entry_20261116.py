"""Explicit incident resolution and source-bound JSON durability observer.

The original fixed 35-task scope, requests, models and budgets stay unchanged.
short_train_25 is irrecoverably excluded, never retried. Only unstarted fixed
tasks may follow the closed source review of batch three.
"""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_expansion_campaign_20261116 as campaign
import run_expansion_granted_20261116 as authorization
import expansion_batch_review_20261116 as driver
import prepare_expansion_review_reuse_20261116 as source
import durable_collection_io_20261116 as durable

driver.source = source
OBSERVER = campaign.OUT / 'durable_io_observer'
SPOOL = Path('/opt/industrial-runtime/durable-api-spool/expansion_20261116')
LOST = 'c9086ada60344e81b9f6a4b019287dc9'


def prepare_observer():
    authorization.require_grant(driver.GRANT, 3)
    campaign.check()
    assert not OBSERVER.exists()
    OBSERVER.mkdir()
    smoke = []
    with tempfile.TemporaryDirectory(dir=OBSERVER, prefix='probe_') as temp:
        writer = durable.DurableWriter(OBSERVER, SPOOL / 'offline_smoke')
        for i in range(12):
            path = Path(temp) / ('%02d.json' % i)
            value = {'synthetic_offline_probe': True, 'index': i, 'content': '中文 storage smoke test ' * 512}
            writer(path, value)
            raw = path.read_bytes()
            assert json.loads(raw) == value
            smoke.append({'index': i, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
    driver.write_once(OBSERVER / 'actual_filesystem_smoke.json', {'passed': True, 'tests': smoke, 'new_api_calls': 0})
    paths = [Path(__file__).resolve(), Path(durable.__file__).resolve(),
             campaign.ROOT / 'tests/industrial/test_durable_collection_io_20261116.py',
             campaign.OUT.parent / 'durable_collection_io_tests.xml',
             campaign.OUT / 'old_response_loss_reproduction.json',
             campaign.OUT / 'storage_probe_after_batch3.json', OBSERVER / 'actual_filesystem_smoke.json']
    driver.write_once(OBSERVER / 'manifest.json', {
        'parent_campaign_manifest_sha256': campaign.sha(campaign.OUT / 'manifest.json'),
        'parent_grant_sha256': campaign.sha(driver.GRANT), 'files': {str(p): campaign.sha(p) for p in paths},
        'observer': 'local immutable JSON spool followed by exclusive atomic durable remote persistence',
        'models_requests_runtime_scoring_budgets_unchanged': True,
        'affected_scope': 'batch03 qualified source review and fixed unstarted teacher batches04-07 with their reviews',
        'network_retries': 0, 'lost_original_response_reconstructed': False,
        'offline_tests': 5, 'actual_filesystem_smoke_tests': 12, 'new_api_calls': 0})
    return {'observer_prepared': True, 'new_api_calls': 0}


def verify_observer():
    manifest = campaign.read(OBSERVER / 'manifest.json')
    assert manifest['parent_campaign_manifest_sha256'] == campaign.sha(campaign.OUT / 'manifest.json')
    assert manifest['parent_grant_sha256'] == campaign.sha(driver.GRANT)
    for path, digest in manifest['files'].items():
        assert campaign.sha(path) == digest, path
    return manifest


@contextlib.contextmanager
def installed_observer():
    manifest = verify_observer()
    original_check = campaign.check
    original_writer = campaign.pilot.write
    review_writer = driver.reviewer.write
    writer = durable.DurableWriter(campaign.OUT, SPOOL / 'actual_records')
    def checked():
        value = original_check()
        verify_observer()
        value['files'].update(manifest['files'])
        value['files'][str(OBSERVER / 'manifest.json')] = campaign.sha(OBSERVER / 'manifest.json')
        incident = OBSERVER / 'batch03_incident_resolution.json'
        if incident.exists():
            value['files'][str(incident)] = campaign.sha(incident)
        return value
    campaign.check = checked
    campaign.pilot.write = writer
    driver.reviewer.write = writer
    try:
        yield
    finally:
        campaign.check = original_check
        campaign.pilot.write = original_writer
        driver.reviewer.write = review_writer


def prepare_batch3_after_incident():
    directory, out = driver.configure(3)
    driver.check_review_consent(3)
    manifest = campaign.check()
    report = campaign.read(directory / 'report.json')
    assert len(report['results']) == 5 and not report['not_executed']
    stops = [r for r in report['results'] if r['stop_reasons']]
    assert len(stops) == 1 and stops[0]['task_id'] == 'short_train_25'
    failed = stops[0]
    assert failed['stop_reasons'] == ['runtime_or_provider_error']
    assert not failed['summary']['inflight'] and not failed['summary']['budget']['unknown_usage_calls']
    assert not failed['score']['effect_counts'] and failed['score']['illegal_proposals'] == 0
    lost = directory / 'short_train_25' / (LOST + '_response.json')
    assert lost.is_file() and lost.stat().st_size == 0
    cfg = campaign.read(directory / 'short_train_25/pilot_control.json')
    with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
        assert db.execute("SELECT count(*) FROM reservations WHERE status IN ('reserved','settling')").fetchone()[0] == 0
        receipt = db.execute('SELECT r.actual,r.status,o.usage_json,o.operation_id FROM reservations r JOIN operation_accounting o ON o.reservation_id=r.id WHERE r.id=?', (LOST,)).fetchone()
        assert receipt and receipt[0] == 4868 and receipt[1] == 'http_200' and receipt[3] == campaign.OP_ID
        assert json.loads(receipt[2])['total_tokens'] == receipt[0]
    incident = {'status': 'resolved_as_excluded_source_loss_with_observer_repair',
        'task_id': 'short_train_25', 'reservation_id': LOST, 'response_path': str(lost),
        'response_bytes': 0, 'response_sha256': campaign.sha(lost), 'actual_tokens': receipt[0],
        'http_return_known_usage_known_action_content_lost': True,
        'actual_effects': {}, 'original_failure_verdict_unmodified': True,
        'original_verdict_sha256': campaign.sha(directory / 'short_train_25/verdict.json'),
        'underlying_os_errno_not_logged_and_not_retroactively_known': True,
        'response_loss_software_path_reproduced_offline': True,
        'repair': 'immutable local response before atomic remote write; tested injected failures and real filesystem',
        'observer_manifest_sha256': campaign.sha(OBSERVER / 'manifest.json'),
        'whole_episode_excluded': True, 'retry_permitted': False,
        'continuation_only_after_qualified_batch03_source_review': True}
    driver.write_once(OBSERVER / 'batch03_incident_resolution.json', incident)
    driver.write_once(directory / 'OPERATION_CLOSED.json', {
        'batch': 3, 'teacher_execution_closed': True, 'automatic_retry': False,
        'incident_resolution': str(OBSERVER / 'batch03_incident_resolution.json'), 'time': time.time()})
    files = dict(manifest['files'])
    files[str(OBSERVER / 'batch03_incident_resolution.json')] = campaign.sha(OBSERVER / 'batch03_incident_resolution.json')
    files[str(driver.GRANT)] = campaign.sha(driver.GRANT)
    files[str(Path(driver.__file__).resolve())] = campaign.sha(driver.__file__)
    files[str(Path(source.__file__).resolve())] = campaign.sha(source.__file__)
    driver.write_once(directory / 'manifest.json', {
        'operation_id': campaign.OP_ID, 'batch': 3, 'files': files,
        'cases': [c for c in manifest['cases'] if c['batch'] == 3],
        'incident': incident, 'original_campaign_manifest_sha256': campaign.sha(campaign.OUT / 'manifest.json')})
    source.prepare()
    result = driver.reviewer.prepare(out)
    consent = driver.check_review_consent(3)
    grant = campaign.read(out / 'approval_template_NOT_AUTHORIZED.json')
    grant.update(approved=True, expires_unix=consent['expires_unix'],
                 user_instruction_reference=consent['user_reply_reference'] + ': ' + consent['explicit_user_reply'],
                 parent_grant_sha256=campaign.sha(driver.GRANT))
    driver.write_once(out / 'explicit_review_grant.json', grant)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['prepare-observer', 'prepare-incident-review', 'teacher', 'prepare-review', 'review', 'close'])
    p.add_argument('--batch', type=int, choices=range(3, 8))
    args = p.parse_args()
    if args.mode == 'prepare-observer':
        result = prepare_observer()
    else:
        if args.batch is None:
            p.error('--batch required')
        with installed_observer():
            if args.mode == 'prepare-incident-review':
                assert args.batch == 3
                result = prepare_batch3_after_incident()
            elif args.mode == 'teacher':
                assert args.batch >= 4
                authorization.require_grant(driver.GRANT, args.batch)
                assert (OBSERVER / 'batch03_incident_resolution.json').is_file()
                result = campaign.execute(args.batch)
            else:
                result = {'prepare-review': driver.prepare, 'review': driver.execute_review, 'close': driver.close}[args.mode](args.batch)
    print(json.dumps(result, ensure_ascii=False), flush=True)
