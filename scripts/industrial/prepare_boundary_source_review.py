"""Preserve complete public decision inputs and original outputs for offline review.

This creates review candidates only, never an accepted data card or teacher labels
from scripted actions. The checkpoint and provider identity remain reviewable.
"""
import argparse
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(directory, output):
    directory, output = Path(directory).resolve(), Path(output).resolve()
    plan = json.loads((directory / 'plan.json').read_text())
    checkpoint = directory / 'checkpoint'
    manifest = json.loads((checkpoint / 'manifest.json').read_text())
    for name, digest in manifest['files'].items():
        if sha(checkpoint / name) != digest:
            raise ValueError('checkpoint digest mismatch: ' + name)
    trace_path = checkpoint / 'trace.jsonl'
    trace = [json.loads(line) for line in trace_path.read_text().splitlines()]
    decisions, pending = [], None
    for line, event in enumerate(trace, 1):
        kind = event.get('kind')
        if kind == 'coordinator_input':
            if pending is not None:
                raise ValueError('unresolved coordinator decision')
            pending = {'input_line': line, 'input': event}
        elif kind == 'coordinator_output' and pending is not None:
            pending.update(output_line=line, output=event)
        elif kind == 'coordinator_action' and pending is not None:
            pending.update(action_line=line, action=event['action'])
        elif kind == 'action_rejected':
            raise ValueError('rejected decision: do not admit episode')
        elif kind == 'action_result' and pending is not None:
            if 'output' not in pending or 'action' not in pending:
                raise ValueError('missing original model output or action')
            visible = json.loads(pending['input']['messages'][-1]['content'])
            if pending['action']['state_version'] != visible['state_version']:
                raise ValueError('decision state identity mismatch')
            pending.update(result_line=line, result=event)
            decisions.append(pending)
            pending = None
    if pending is not None or not decisions:
        raise ValueError('incomplete or empty episode')
    output.mkdir(parents=True, exist_ok=False)
    packet = output / 'decisions.json'
    packet.write_text(json.dumps(decisions, ensure_ascii=False, indent=2) + '\n')
    report = {
        'status': 'source_review_pending_not_training_data',
        'run_id': plan['run_id'], 'task_id': plan['public']['task_id'],
        'models': plan['models'], 'decisions': len(decisions),
        'group': plan['private']['group'], 'family': plan['private']['family'],
        'split': plan['private']['split'], 'checkpoint_verified': True,
        'files': {str(p): sha(p) for p in [trace_path, directory / 'plan.json',
                  directory / 'summary.json', checkpoint / 'coordinator.api.jsonl', packet]},
        'public_inputs_and_original_outputs_complete': True,
        'private_expected_answers_in_decision_packet': False,
        'accepted_for_training': False,
    }
    (output / 'manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory')
    parser.add_argument('output')
    args = parser.parse_args()
    print(json.dumps(prepare(args.directory, args.output), ensure_ascii=False, indent=2))
