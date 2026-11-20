"""Predeclare bounded open goals; private mechanisms never enter public prompts."""
import copy
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data/industrial/normal_primary_20261117'
OUT = ROOT / 'data/industrial/system_open_normal_20261120'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def main():
    templates = [json.loads(s) for s in (DATA / 'private.jsonl').read_text().splitlines() if json.loads(s)['split'] == 'diagnostic']
    original_public = {p['task_id']: p for p in map(json.loads, (DATA / 'public.jsonl').read_text().splitlines())}
    if OUT.exists():
        raise FileExistsError('frozen task package already exists')
    OUT.mkdir(parents=True)
    public, private, groups = [], [], {}
    targets = [(6.5, 'diagnostic')] + [(x, 'train' if i < 4 else 'validation') for i, x in enumerate([6, 9, 11, 13, 14, 15])]
    for template in templates:
        for target, split in targets:
            spec = copy.deepcopy(template)
            source = original_public[template['task_id']]
            mechanism = spec['normal_primary']['mechanism']
            initial = target if mechanism == 'cleanable_fouling' else 5.0
            condition = {'mechanism': mechanism, 'initial_setpoint': initial, 'public_target': target,
                         'equipment': spec['scenario']['equipment_override'], 'delay_ticks': 0,
                         'query_failures': 0, 'normal_approval': True}
            condition_group = digest(condition)
            if condition_group in groups:
                raise ValueError('duplicate semantic condition')
            groups[condition_group] = split
            task_id = 'open_normal_' + digest({'index': len(private), 'version': 'system_v1'})[:12]
            goal = re.sub(r'temperature_setpoint=\d+(?:\.\d+)?', 'temperature_setpoint=' + str(target), source['goal'])
            p = {**source, 'task_id': task_id, 'goal': goal}
            spec.update(task_id=task_id, split=split, condition_group=condition_group,
                evaluation_limit='Three shared simulator mechanisms; conditions grouped before calls; no unseen-mechanism claim.')
            spec['normal_primary']['public_target'] = float(target)
            spec['scenario']['normal_initial_parameters']['temperature_setpoint'] = float(initial)
            spec['scenario']['seed'] = 201100 + len(private)
            if mechanism != 'cleanable_fouling':
                spec['scenario']['recovery_profile']['target_setpoint'] = float(target)
            spec['source_template_task_id'] = template['task_id']
            spec['same_mechanism_as_old_data'] = True
            public.append(p);private.append(spec)
    assert len(private) == 21
    assert all(not any(word in p['goal'] for word in ['cleanable_fouling', 'setpoint_only', 'combined_fouling']) for p in public)
    for name, rows in [('public.jsonl', public), ('private.jsonl', private)]:
        (OUT / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
    manifest = {'schema': 'system_open_normal_v1', 'count': 21, 'canary': 3,
        'train_candidates': 12, 'validation_candidates': 6, 'independent_mechanisms': 3,
        'original_dev_untouched': True, 'legacy_169_episodes_not_mixed_into_first_sft': True,
        'attempt_count_not_success_quota': True, 'condition_groups': groups,
        'known_limits': ['Same simulator and mechanisms as historical data/dev.',
            'Target variations are different conditions, not independent physics.',
            'Historical goal parsing was incomplete; do not claim all old semantic conditions are held out.'],
        'sha256': {name: hashlib.sha256((OUT / name).read_bytes()).hexdigest() for name in ['public.jsonl','private.jsonl']}}
    (OUT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k: manifest[k] for k in ['count','canary','train_candidates','validation_candidates']}, ensure_ascii=False))

if __name__ == '__main__':
    main()
