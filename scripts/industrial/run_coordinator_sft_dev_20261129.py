"""Freeze and run one fixed-nine dev arm for the validation-selected 8B coordinator."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import httpx
import prepare_dev_temporal_review_20261129 as semantic
import run_system_agents_20261120 as actor
from local_8b_identity import MODEL
from local_8b_sft_identity import selected_policy
from run_system_reviews_20261120 import read, sha, write


BASE = actor.ROOT / 'artifacts/industrial/system_agents_20261120/v4_completion_workorder_budget/base_dev9'
CALIBRATION = BASE / 'independent_review_execution_20261127/plan.json'
MODEL_PYTHON = '/opt/industrial-envs/env-verl/bin/python'


def comparison_basis(base, candidate):
    base_manifest = read(base / 'manifest.json')
    candidate_manifest = read(candidate / 'manifest.json')
    matching = ('protocol', 'scoring_version', 'split', 'coordinator', 'local_context_profile', 'api_profile_sha256',
                'task_data_sha256', 'framework_versions', 'ordinary_quality_failures_continue',
                'engineering_unknown_or_stop_halts', 'auto_retry', 'approved_exact_simulation_plans_only')
    if any(base_manifest[k] != candidate_manifest[k] for k in matching):
        raise ValueError('dev experiment changed a frozen base-arm setting')
    if len(base_manifest['cases']) != 9 or len(candidate_manifest['cases']) != 9:
        raise ValueError('the comparison requires both complete fixed-nine plans')
    policy = candidate_manifest['local_coordinator_policy']
    identifiers = {'run_id', 'task_scope', 'operator_stop_path'}
    tasks = []
    for left, right in zip(base_manifest['cases'], candidate_manifest['cases'], strict=True):
        plan_paths = [Path(item['path']) / 'plan.json' for item in (left, right)]
        if any(sha(p) != item['plan_sha256'] for p, item in zip(plan_paths, (left, right), strict=True)):
            raise ValueError('frozen dev case has changed')
        a, b = map(read, plan_paths)
        if a['models']['coordinator'] != 'Qwen3-8B:base' or b['models']['coordinator'] != policy['model']:
            raise ValueError('base or selected coordinator identity does not match its evaluation arm')
        a['models'].pop('coordinator')
        b['models'].pop('coordinator')
        if {k: v for k, v in a.items() if k not in identifiers} != {k: v for k, v in b.items() if k not in identifiers}:
            raise ValueError('dev case settings differ beyond model identity or the new operation namespace')
        tasks.append(a['public']['task_id'])
    return {'task_ids': tasks, 'base_operation_id': base_manifest['operation_id'],
            'base_manifest_sha256': sha(base / 'manifest.json'), 'sft_operation_id': candidate_manifest['operation_id'],
            'sft_manifest_sha256': sha(candidate / 'manifest.json'), 'coordinator_policy': policy,
            'settings': {k: candidate_manifest[k] for k in ('scoring_version', 'protocol', 'local_context_profile')},
            'scope_source_sha256': {str(path): sha(path) for path in (Path(__file__), CALIBRATION,
                                                                     Path(semantic.__file__), Path(actor.__file__))},
            'paid_expert_calls_upper_bound': 9 * 120, 'task_token_budget_total': 9 * 1280000,
            'paid_calls_sent': 0}


def prepare(formal, base, output):
    formal, base, output = (p.resolve() for p in (formal, base, output))
    training = read(formal / 'manifest.json')
    if Path(training['dev_base']).resolve() != base or selected_policy(formal)['selected_step'] not in training['checkpoint_steps']:
        raise ValueError('fixed base comparison and its actual selected checkpoint required')
    manifest = read(base / 'manifest.json')
    data = Path(next(iter(manifest['task_data_sha256']))).parent
    if any(sha(p) != digest for p, digest in manifest['task_data_sha256'].items()):
        raise ValueError('fixed dev dataset changed')
    actor.prepare(output, split='dev', coordinator='local', dataset=data, parent_operation=base,
                  scoring_version=manifest['scoring_version'], local_yarn=True, local_adapter_selection=formal)
    result = comparison_basis(base, output)
    write(output / 'comparison_basis.json', result)
    return result


def run(output, base, reply):
    output, base = output.resolve(), base.resolve()
    basis = read(output / 'comparison_basis.json')
    if comparison_basis(base, output) != basis:
        raise ValueError('the frozen same-protocol dev comparison changed')
    instruction = reply.replace('**', '').replace('`', '').strip().rstrip('。 .')
    if instruction != '授权SFT对照 ' + basis['sft_operation_id']:
        raise PermissionError('explicit frozen dev actor authorization required')
    policy = basis['coordinator_policy']
    profile = basis['settings']['local_context_profile']['profile']
    actor.authorize_operation(output, reply)
    env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1', 'CUDA_VISIBLE_DEVICES': '0,1'}
    with (output / 'local_model.log').open('x') as log:
        server = subprocess.Popen([MODEL_PYTHON, '-u', str(actor.ROOT/'scripts/industrial/serve_local_coordinator.py'),
                    '--model', str(MODEL), '--adapter', policy['adapter_path'], '--adapter-selection', policy['formal_directory'],
                    '--port', '18081', '--context', str(profile['context']), '--attention', 'flash_attention_2',
                    '--context-profile', str(actor.YARN_PROFILE), '--audit', str(output / 'local_model_audit.jsonl')],
                    stdout=log, stderr=subprocess.STDOUT, env=env)
        try:
            deadline = time.monotonic() + 300
            with httpx.Client(trust_env=False, timeout=2) as client:
                while time.monotonic() < deadline and server.poll() is None:
                    try:
                        health = client.get('http://127.0.0.1:18081/health').raise_for_status().json()
                    except httpx.TransportError:
                        time.sleep(2)
                        continue
                    if health['model'] != policy['model'] or health['policy_version'] != policy['policy_version']:
                        raise ValueError('dev loopback served a different coordinator policy')
                    break
                else:
                    raise RuntimeError('selected local coordinator did not reach verified readiness')
            summary = actor.execute(output, rag_device='cuda:0')
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=30)
    result = {'n': summary['n'], 'program_success_count': summary['program_success_count'],
              'full_split_measured': summary['full_split_measured']}
    if summary['full_split_measured'] and summary['program_success_count']:
        result['independent_review'] = semantic.prepare(output, output / 'independent_temporal_review_source_20261129',
                     output / 'independent_temporal_review_execution_20261129', CALIBRATION)
    elif summary['full_split_measured']:
        result['confirmed_primary_success_count'] = 0
    write(output / 'dev_workflow.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    build = modes.add_parser('prepare')
    build.add_argument('formal', type=Path)
    build.add_argument('output', type=Path)
    execute = modes.add_parser('execute')
    execute.add_argument('output', type=Path)
    execute.add_argument('--reply-file', type=Path, required=True)
    args = parser.parse_args()
    if args.mode == 'prepare':
        result = prepare(args.formal, BASE, args.output)
    else:
        result = run(args.output, BASE, args.reply_file.read_text())
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
