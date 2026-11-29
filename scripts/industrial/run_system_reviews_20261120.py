"""Exact-body review execution, separately authorized from actor generation."""
from __future__ import annotations
import argparse
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).resolve().parent)]
import operation_fee_waiver_20261114 as accounting
from industrial_agent.api_config import endpoint_for_model, PROFILE_SHA256
from industrial_agent.api_sizing import input_bytes
from industrial_agent.deepseek_transport import post
from industrial_agent.provider import credential, read_usage
from industrial_agent.source_bound_judge_20261114 import value_sha
from review_diversity_semantics_v3_20261114 import validate
from industrial_agent.system_agents.data import sha

ENDPOINT = 'https://api.deepseek.com/chat/completions'


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    with Path(path).open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())


def check(out):
    manifest = read(out / 'manifest.json')
    for path, expected in manifest['source_sha256'].items():
        if sha(path) != expected:
            raise ValueError('frozen review source changed: ' + path)
    if manifest['api_profile_sha256'] != PROFILE_SHA256:
        raise ValueError('review API profile changed')
    return manifest, read(out / 'plan.json')


def prepare(source, out):
    source, out = Path(source).resolve(), Path(out).resolve()
    record = read(source)
    if out.exists() or not record['cases'] or record['egress_authorized'] or record['requests_sent']:
        raise ValueError('need new output and unexecuted exact review bodies')
    for path, expected in record['source_files'].items():
        if sha(path) != expected:
            raise ValueError('source package changed')
    if record['model'] != 'deepseek-flash' or record['endpoint'] != ENDPOINT:
        raise ValueError('independent review recipient changed')
    for case in record['cases']:
        if (case['input_bytes'] > 128000 or case['input_bytes'] != input_bytes(case['body']['messages'], case['body'])
                or case['body_sha256'] != value_sha(case['body']) or case['body']['max_tokens'] != 8192):
            raise ValueError('invalid exact review sizing or body')
    out.mkdir(parents=True)
    operation_id = 'system_review_' + uuid.uuid4().hex[:16]
    plan = {'schema': 'system_whole_episode_execution_v1', 'operation_id': operation_id,
            'cases': record['cases'], 'episodes': record['episodes'],
            'operation_manifest_sha256': record['operation_manifest_sha256'],
            'source_plan': str(source), 'source_plan_sha256': sha(source),
            'automatic_retry': False, 'accepted_for_training': False}
    if 'program_scoring' in record:
        plan['program_scoring'] = record['program_scoring']
    write(out / 'plan.json', plan)
    proof = {'schema': 'current_operation_accounting_only_v1', 'user_authorized': False,
             'operation_id': operation_id, 'operation_root': str(out),
             'task_ids': [r['task_id'] for r in record['episodes']],
             'scope': 'fixed independent whole-public-episode bodies once, no automatic retries'}
    write(out / 'pending_grant.json', proof)
    cfg = read(ROOT.parent / 'industrial-persistent/api_spending_control.json')
    cfg.update(paid_api_enabled=True, batch_id=operation_id, allowed_models=['deepseek-flash'],
               max_input_bytes=128000, max_output_tokens=8192, max_inflight=1,
               complete_task_envelope_required=False, operation_plan=str(out / 'plan.json'))
    write(out / 'pending_control.json', cfg)
    files = dict(record['source_files']);files[str(source)] = sha(source)
    for path in [Path(__file__).resolve(), Path(accounting.__file__).resolve(),
                 ROOT / 'src/industrial_agent/deepseek_transport.py',
                 ROOT / 'src/industrial_agent/provider.py', ROOT / 'src/industrial_agent/spending.py',
                 ROOT / 'src/industrial_agent/api_config.py',
                 ROOT / 'scripts/industrial/review_diversity_semantics_v3_20261114.py',
                 out / 'plan.json', out / 'pending_grant.json', out / 'pending_control.json']:
        files[str(path)] = sha(path)
    manifest = {'operation_id': operation_id, 'source_sha256': files,
                'api_profile_sha256': PROFILE_SHA256, 'model': 'deepseek-flash', 'endpoint': ENDPOINT,
                'calls': len(plan['cases']), 'sum_input_bytes': sum(c['input_bytes'] for c in plan['cases']),
                'max_output_tokens_each': 8192, 'requests_sent': 0}
    write(out / 'manifest.json', manifest)
    return {k: manifest[k] for k in ['operation_id', 'calls', 'sum_input_bytes', 'requests_sent']}


def authorize(out, actual_user_reply):
    out = Path(out).resolve();manifest, plan = check(out)
    if not actual_user_reply.strip() or (out / 'execution_started.json').exists():
        raise ValueError('new actual reply must precede any review execution')
    grant = read(out / 'pending_grant.json')
    cfg = read(out / 'pending_control.json')
    grant.update(user_authorized=True, actual_user_reply=actual_user_reply,
                 manifest_sha256=sha(out / 'manifest.json'), endpoint=ENDPOINT,
                 model='deepseek-flash', calls=len(plan['cases']))
    write(out / 'current_review_grant.json', grant)
    cfg['operation_fee_waiver'] = {'path': str(out / 'current_review_grant.json'),
                                  'sha256': sha(out / 'current_review_grant.json')}
    write(out / 'authorized_control.json', cfg)
    write(out / 'authorized_control_identity.json', {'sha256': sha(out / 'authorized_control.json')})
    return {'operation_id': manifest['operation_id'], 'user_authorized': True}


def execute(out):
    out = Path(out).resolve();manifest, plan = check(out)
    grant = read(out / 'current_review_grant.json')
    cfg = read(out / 'authorized_control.json')
    if (grant.get('user_authorized') is not True or grant.get('manifest_sha256') != sha(out / 'manifest.json')
            or grant.get('calls') != len(plan['cases']) or grant.get('endpoint') != ENDPOINT
            or sha(out / 'authorized_control.json') != read(out / 'authorized_control_identity.json')['sha256']):
        raise PermissionError('actual independent review grant does not bind the frozen bodies')
    if (out / 'OPERATION_CLOSED.json').exists() or (out / 'STOP_REQUESTED.json').exists():
        raise PermissionError('closed/stopped review never automatically reopens')
    if endpoint_for_model('deepseek-flash') != ENDPOINT:
        raise ValueError('independent review endpoint changed')
    key = credential('deepseek-flash')
    import httpx
    results, stop = [], None
    with (out / 'review.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write(out / 'execution_started.json', {'at': time.time(), 'grant_sha256': sha(out / 'current_review_grant.json')})
        try:
            for case in plan['cases']:
                if (out / 'STOP_REQUESTED.json').exists():
                    raise RuntimeError('user review stop')
                request = case['body']
                if value_sha(request) != case['body_sha256']:
                    raise ValueError('prepared exact body changed')
                reservation = accounting.reserve(cfg, 'deepseek-flash', case['input_bytes'], 8192,
                    request['messages'], request, purpose='source_bound_semantic_review_20261114',
                    request_scope=str(out / 'review.api.jsonl'),
                    probe={'plan_sha256': value_sha(plan), 'case_id': case['case_id']})
                with (out / 'review.api.jsonl').open('a') as stream:
                    stream.write(json.dumps({'case_id': case['case_id'], 'reservation_id': reservation['id'], 'body_sha256': case['body_sha256']}) + '\n')
                    stream.flush();os.fsync(stream.fileno())
                status, usage, failure, judgment, financial_error = None, None, None, None, None
                try:
                    if endpoint_for_model('deepseek-flash') != ENDPOINT:
                        raise ValueError('independent review endpoint changed')
                    with httpx.Client(timeout=300, trust_env=False, transport=httpx.HTTPTransport(retries=0), follow_redirects=False) as client:
                        response = post(client, ENDPOINT, key, request, 300)
                    status = response.status_code;raw = response.content
                    write(out / (reservation['id'] + '_response.json'), {
                        'case_id': case['case_id'], 'http_status': status,
                        'raw_response_b64': base64.b64encode(raw).decode(),
                        'raw_response_sha256': hashlib.sha256(raw).hexdigest(), 'body_sha256': case['body_sha256']})
                    data = response.json();usage = read_usage(data) if status == 200 else None
                    if status != 200 or usage is None or data.get('model') != 'deepseek-flash' or usage['completion_tokens'] > 8192:
                        financial_error = 'http_identity_usage_or_cap';raise ValueError(financial_error)
                    choice = data['choices'][0]
                    if choice['finish_reason'] != 'stop':
                        raise ValueError('incomplete review: ' + str(choice['finish_reason']))
                    judgment = validate(choice['message'], case['rows'])
                except Exception as error:
                    failure = {'kind': type(error).__name__, 'message': str(error)}
                    if usage is None:
                        financial_error = financial_error or 'unknown_usage'
                finally:
                    settled = accounting.settle(reservation, usage, status, failure_reason=financial_error)
                calibrated = not case['expected_calibration'] or judgment is not None and judgment['rows'][0]['verdict'] == case['expected_calibration']
                result = {'case_id': case['case_id'], 'rows': case['rows'], 'judgment': judgment,
                          'transport_and_format_passed': failure is None, 'calibration_passed': calibrated,
                          'error': failure, 'reservation_id': reservation['id'], 'usage': usage,
                          'settlement_halt': settled.get('halt_reason'), 'data_accepted': False}
                write(out / (case['case_id'] + '.json'), result);results.append(result)
                print(json.dumps({'case': case['case_id'], 'transport_and_format_passed': failure is None, 'calibration_passed': calibrated}), flush=True)
                if failure or not calibrated or settled.get('halt_reason'):
                    stop = case['case_id'];break
        except Exception as error:
            stop = {'kind': type(error).__name__, 'message': str(error)}
            raise
        finally:
            write(out / 'report.json', {'operation_id': manifest['operation_id'], 'results': results,
                                      'stop': stop, 'accepted_for_training': False, 'automatic_retry': False})
            write(out / 'OPERATION_CLOSED.json', {'at': time.time(), 'automatic_continuation': False})
    return {'completed': len(results), 'expected': len(plan['cases']), 'stop': stop}


def adjudicate(out):
    out = Path(out).resolve();manifest, plan = check(out)
    report = read(out / 'report.json')
    if (not (out / 'OPERATION_CLOSED.json').exists() or report['stop'] is not None
            or len(report['results']) != len(plan['cases'])):
        raise ValueError('complete successful transport/calibration review required')
    judgments = {}
    cfg = read(out / 'authorized_control.json')
    for expected, result in zip(plan['cases'], report['results']):
        if (result['case_id'] != expected['case_id'] or result['rows'] != expected['rows']
                or not result['transport_and_format_passed'] or not result['calibration_passed']):
            raise ValueError('review coverage or calibration failure')
        receipt = read(out / (result['reservation_id'] + '_response.json'))
        raw = base64.b64decode(receipt['raw_response_b64'], validate=True)
        if (hashlib.sha256(raw).hexdigest() != receipt['raw_response_sha256']
                or receipt['body_sha256'] != expected['body_sha256'] or receipt['http_status'] != 200):
            raise ValueError('original review response binding mismatch')
        original = json.loads(raw)
        if (original.get('model') != 'deepseek-flash'
                or read_usage(original) != result['usage']
                or original['choices'][0]['finish_reason'] != 'stop'
                or validate(original['choices'][0]['message'], expected['rows']) != result['judgment']):
            raise ValueError('judgment differs from the complete actual reviewer response')
        with sqlite3.connect('file:' + cfg['ledger_path'] + '?mode=ro', uri=True) as db:
            actual = db.execute('SELECT r.status,r.actual,o.operation_id,o.usage_json FROM reservations r JOIN operation_accounting o ON o.reservation_id=r.id WHERE r.id=?', (result['reservation_id'],)).fetchone()
        if (not actual or actual[:3] != ('http_200', result['usage']['total_tokens'], manifest['operation_id'])
                or json.loads(actual[3]) != result['usage']):
            raise ValueError('review has no matching settled actual-usage receipt')
        for row in result['judgment']['rows']:
            if row['row'] in judgments:
                raise ValueError('duplicate whole-episode judgment')
            judgments[row['row']] = row
    episodes = []
    for episode in plan['episodes']:
        indices = episode['rows_0based']
        verdicts = [judgments[i] for i in indices]
        episodes.append({'run_id': episode['episode_id'], 'task_id': episode['task_id'],
                         'accepted': all(v['verdict'] == 'acceptable' for v in verdicts),
                         'whole_episode_reviewed': True, 'verdicts': verdicts,
                         'result_sha256': episode['result_sha256'], 'audit_sha256': episode['audit_sha256']})
    semantics = {'operation_manifest_sha256': plan['operation_manifest_sha256'],
                 'reviewer_independent': True, 'reviewer_model': 'deepseek-flash',
                 'reviewer_endpoint': ENDPOINT, 'episodes': episodes,
                 'review_manifest_sha256': sha(out / 'manifest.json'),
                 'review_report_sha256': sha(out / 'report.json'), 'formal_training_activated': False}
    actor = Path(plan['source_plan']).parent.parent
    actor_summary = read(actor / 'summary.json')
    if sha(actor / 'manifest.json') != plan['operation_manifest_sha256']:
        raise ValueError('actor operation identity mismatch')
    accepted = sum(e['accepted'] for e in episodes)
    program_scoring = plan.get('program_scoring')
    program_count = actor_summary['program_success_count']
    if program_scoring is not None:
        eligible = {r['run_id'] for r in program_scoring['episodes'] if r['program_success']}
        if len(eligible) != program_scoring['program_success_count'] or any(
                episode['run_id'] not in eligible for episode in episodes):
            raise ValueError('reviewed episode scope differs from the verified scoring record')
        program_count = len(eligible)
        semantics['program_scoring_version'] = program_scoring['version']
        semantics['archived_program_scoring_version'] = program_scoring['archived_version']
    missing = program_count - len(episodes)
    if missing < 0:
        raise ValueError('reviewed episode count exceeds actual program successes')
    available = actor_summary['full_split_measured'] and missing == 0
    write(out / 'semantic_review.json', semantics)
    evaluation = {'fixed_denominator': actor_summary['expected_n'], 'attempted_n': actor_summary['n'],
                  'program_success_count': program_count,
                  'confirmed_primary_success_count': accepted, 'unreviewed_program_success_count': missing,
                  'primary_success_rate_available': available,
                  'primary_success_rate': accepted / actor_summary['expected_n'] if available else None,
                  'confirmed_lower_bound': accepted / actor_summary['expected_n'],
                  'semantic_review_sha256': sha(out / 'semantic_review.json')}
    write(out / 'evaluation.json', evaluation)
    return evaluation


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['prepare', 'execute', 'adjudicate'])
    parser.add_argument('output', type=Path)
    parser.add_argument('--source', type=Path)
    args = parser.parse_args()
    if args.mode == 'prepare' and args.source is None:
        parser.error('prepare requires a closed-operation exact source review plan')
    value = prepare(args.source, args.output) if args.mode == 'prepare' else execute(args.output) if args.mode == 'execute' else adjudicate(args.output)
    print(json.dumps(value, ensure_ascii=False))
