"""Observe the active nine, then run the separately approved new teacher pilot.

Never re-executes an existing operation and never sends external review calls.
Expansion waits for actual pilot/review/data-format evidence, not just this watcher.
"""
from __future__ import annotations
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_system_episodes_20261120 import prepare

OUT = ROOT / 'artifacts/industrial/system_agents_20261120'


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    with Path(path).open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())


def completed(operation, expected):
    summary = read(operation / 'summary.json')
    if (not summary['full_split_measured'] or summary['n'] != expected
            or any(r['classification'] in {'engineering_stop', 'user_stop'} for r in summary['records'])):
        raise RuntimeError('previous operation stopped for engineering/user/unknown; no next operation launched')
    return summary


def run():
    with (OUT / 'followthrough.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        base, pilot = OUT / 'base_dev9_frozen', OUT / 'teacher_canary_frozen'
        if not (base / 'started.json').exists() or (pilot / 'started.json').exists():
            raise ValueError('observe the current baseline only; never restart a teacher attempt')
        for operation in [base, pilot]:
            grant = read(operation / 'current_operation_grant.json')
            if grant.get('user_authorized') is not True:
                raise PermissionError('actual operation grant required')
        write(OUT / 'followthrough_started.json', {'pid': os.getpid(), 'time': time.time(),
            'scope': 'observe active base9; execute approved teacher3 only after full base9; prepare public review locally',
            'expansion_auto_start': False, 'external_review_authorized': False})
        try:
            while not (base / 'OPERATION_CLOSED.json').exists():
                if (OUT / 'FOLLOWTHROUGH_STOP.json').exists():
                    raise RuntimeError('followthrough stopped; active task retains its own stop control')
                time.sleep(5)
            baseline = completed(base, 9)
            with (pilot / 'execution.log').open('x') as stream:
                child = subprocess.run([sys.executable, '-u', str(ROOT / 'scripts/industrial/run_system_agents_20261120.py'),
                    'execute', '--output', str(pilot)], cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
            if child.returncode:
                raise RuntimeError('teacher operation process exited; inspect original logs, no retry')
            teacher = completed(pilot, 3)
            packages = []
            for operation in [base, pilot]:
                result = prepare(operation, operation / 'whole_episode_source_review')
                packages.append({'operation': str(operation), **result})
            write(OUT / 'review_preparation_complete.json', {
                'baseline_program_success': baseline['program_success_count'],
                'teacher_program_success': teacher['program_success_count'],
                'packages': packages, 'requests_sent': 0,
                'next_step': 'independent review requires separate actual approval if any candidates exist; no expansion until pilot chain verified',
                'expansion_started': False})
        except Exception as error:
            write(OUT / 'followthrough_stopped.json', {'kind': type(error).__name__, 'message': str(error),
                  'automatic_retry': False, 'time': time.time()})
            raise


if __name__ == '__main__':
    run()
