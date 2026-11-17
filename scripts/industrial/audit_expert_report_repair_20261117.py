"""Reproduce saved expert-input conflicts and measure a lossless repair offline."""
import copy
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src')]
from industrial_agent.api_sizing import input_bytes
from industrial_agent.current_report_view_20261117 import restore
from industrial_agent.expert_context import intern_messages, restore_messages, semantic_messages
from industrial_agent.normal_prompt_20261117 import NormalRuntime

BASE = ROOT / 'artifacts/industrial/normal_primary_20261117'
BATCH = BASE / 'teacher3_current_report_repair_v2'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def audit(out):
    out.mkdir(exist_ok=False)
    results, sources = [], {}
    for case in ('case_01', 'case_02'):
        checkpoint = BATCH / case / 'checkpoint/state.sqlite'
        sources[str(checkpoint)] = sha(checkpoint)
        with sqlite3.connect('file:' + str(checkpoint.resolve()) + '?mode=ro', uri=True) as db:
            for path in sorted((BATCH / case / 'expert_contexts').glob('*.json')):
                saved = json.loads(path.read_text())
                sources[str(path)] = sha(path)
                messages = copy.deepcopy(saved['last_request_navigation_messages'])
                old = json.loads(messages[1]['content'])
                view = old['state']
                rt = object.__new__(NormalRuntime)
                rt.prompt_variant = 'chinese'
                rt.store = SimpleNamespace(connection=db)
                rt.spec = {'kind': old['authorized_goal_kind']}
                rt.public_state = lambda: copy.deepcopy(view)
                fixed = rt.expert_context(saved['role'], old['instruction'], navigation=False)
                assert restore(dict(fixed, current_state=fixed['state'])) == view
                assert all('summary' not in r and 'gaps' not in r
                           for r in fixed['state'].get('expert_results', {}).values())
                messages[1]['content'] = json.dumps(fixed, ensure_ascii=False, separators=(',', ':'))
                messages[0]['content'] += rt.expert_context_guidance()
                wire, stats = intern_messages(messages)
                assert semantic_messages(restore_messages(wire)) == semantic_messages(messages)
                assert [m for m in wire if m['role'] == 'assistant'] == [
                    m for m in saved['last_request_navigation_messages'] if m['role'] == 'assistant']
                # Use the last actual payload with the exact delegation instruction.
                # Its messages are replaced, while schema and generation remain frozen.
                log = BATCH / case / (saved['role'] + '.api.jsonl')
                sources[str(log)] = sha(log)
                candidates = []
                for line, event in enumerate(map(json.loads, log.read_text().splitlines()), 1):
                    if event.get('kind') != 'request':
                        continue
                    body = event['payload']
                    original = json.loads(restore_messages(body['messages'])[1]['content'])
                    if original['instruction'] == old['instruction']:
                        candidates.append((line, body))
                assert candidates, path
                # All same-instruction candidates must advertise the same tool schema.
                assert all(c[1].get('tools') == candidates[0][1].get('tools') for c in candidates)
                line, template = candidates[-1]
                size = input_bytes(wire, template)
                approved = [a for a in view.get('approval_options', []) if a['status'] == 'already_approved']
                markers = []
                if approved:
                    for role, report in view.get('expert_results', {}).items():
                        text = json.dumps({k: report.get(k) for k in ('summary', 'gaps')}, ensure_ascii=False)
                        if '待协调者精确批准' in text or '等待批准' in text:
                            markers.append({'role': role, 'original_summary': report.get('summary'),
                                            'current_approved_options': approved})
                record = {'context_path': str(path), 'role': saved['role'],
                          'state_version': view['state_version'], 'conflicts': markers,
                          'revised_bytes': size, 'limit_bytes': 96000,
                          'fits': size <= 96000, 'margin': 96000 - size,
                          'template_log': str(log), 'template_line_1based': line,
                          'lossless_reconstruction': True, 'native_assistant_preserved': True,
                          'recorded_report_versions': {r: v['recorded_at_state_version'] for r, v in
                              fixed['historical_expert_reports'].items()}, 'codec_stats': stats}
                results.append(record)
                if markers:
                    with (out / (saved['subtask_id'] + '_revised_messages.json')).open('x') as stream:
                        json.dump(messages, stream, ensure_ascii=False, indent=2)
    for path in (Path(__file__), ROOT / 'src/industrial_agent/runtime.py',
                 ROOT / 'src/industrial_agent/normal_prompt_20261117.py',
                 ROOT / 'src/industrial_agent/current_report_view_20261117.py',
                 ROOT / 'src/industrial_agent/expert_context.py'):
        sources[str(path.resolve())] = sha(path)
    report = {'status': 'expert_path_conflict_reproduced_and_software_repair_verified',
              'contexts': results, 'contexts_checked': len(results),
              'conflicts_reproduced': sum(bool(r['conflicts']) for r in results),
              'over_96000': sum(not r['fits'] for r in results),
              'max_revised_bytes': max(r['revised_bytes'] for r in results),
              'no_model_gain_claim': True, 'new_external_or_model_requests': 0,
              'new_training_rows': 0, 'scores_changed': False, 'source_files': sources,
              'sizing_scope': 'Last saved expert contexts only, same-instruction frozen tool schema templates. '
                  'No unseen future inputs or model actions simulated. All original history remains.'}
    with (out / 'report.json').open('x') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in report.items() if k not in {'contexts', 'source_files'}},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    audit(parser.parse_args().out.resolve())
