"""Fail closed on missing empirical pre-training evidence for either route."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]


def require_pretraining_acceptance(route,data_sha256,context,context_profile=None):
    from .experiment import require_stage
    active=ROOT/'configs/industrial/verl_active_experiment.json'
    if active.exists():
        experiment,report=require_stage('sft',route=route,path=active)
        config={'shared_training_sha256':experiment['data_sha256']}
    else:
        config=json.loads((ROOT/'configs/industrial/dual_pipeline_comparison.json').read_text())
        path=ROOT/config['formal_training_acceptance']
        if not path.exists():
            raise ValueError('formal training blocked: missing empirical acceptance '+str(path))
        report=json.loads(path.read_text())
    if report.get('status')!='accepted' or report.get('data_sha256')!=data_sha256 or config.get('shared_training_sha256')!=data_sha256:
        raise ValueError('formal training blocked: shared data/acceptance identity mismatch')
    evidence=report['routes'][route]
    for key in ('real_forward_backward','action_mask_verified','optimizer_rng_resume_verified',
                'data_cursor_resume_verified','full_reserved_output_generated','local_baseline_executed'):
        if evidence.get(key) is not True:raise ValueError('formal training blocked: '+route+' '+key)
    if evidence.get('stability_updates',0)<20 or context!=evidence.get('context'):
        raise ValueError('formal training blocked: stability or context evidence mismatch')
    profile_hash=hashlib.sha256(Path(context_profile).read_bytes()).hexdigest() if context_profile else None
    if profile_hash!=evidence.get('context_profile_sha256'):
        raise ValueError('formal training blocked: context profile differs from accepted run')
    if not report.get('source_grounded_semantic_review_passed') or not report.get('common_evaluation_protocol'):
        raise ValueError('formal training blocked: semantic review/common evaluation pending')
    for item in report['evidence_files']:
        target=Path(item['path'])
        if not target.is_absolute():target=ROOT/target
        if hashlib.sha256(target.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('formal training blocked: acceptance evidence changed '+str(target))
    return report
