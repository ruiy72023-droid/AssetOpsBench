"""Explicit 4B route entry. Formal dispatch remains closed until validated.

Keep this entry separate from historical frozen 1.7B and 8B experiments.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / 'configs/industrial/verl_4b_candidate_20261111.json'


def main():
    if sys.argv[1:] not in ([], ['--preflight']):
        raise SystemExit('usage: run_verl_4b_sft.py [--preflight]')
    candidate = json.loads(CONFIG.read_text())
    if candidate['model'] != 'Qwen/Qwen3-4B' or candidate['route'] != 'verl':
        raise ValueError('unexpected model or training route')
    if sys.argv[1:]:
        print(json.dumps(candidate, ensure_ascii=False, indent=2))
        return
    raise SystemExit('4B formal SFT blocked: candidate and dispatcher are not yet accepted; see --preflight')


if __name__ == '__main__':
    main()
