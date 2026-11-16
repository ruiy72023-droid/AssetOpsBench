"""Verify the fixed model shards against upstream LFS digests, without downloads."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / 'artifacts/industrial/qwen3_4b_diagnostic_20261111/official_weight_manifest.json'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('model_dir', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('preserve existing verification evidence')
    manifest = json.loads(MANIFEST.read_text())
    rows = []
    for name, expected in manifest['weights'].items():
        file = args.model_dir / name
        digest = hashlib.sha256()
        with file.open('rb') as stream:
            for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
                digest.update(block)
        rows.append({'file': name, 'size': file.stat().st_size, 'sha256': digest.hexdigest(),
                     'verified': file.stat().st_size == expected['bytes'] and digest.hexdigest() == expected['sha256']})
    result = {'model': manifest['repository'], 'revision': manifest['revision'], 'files': rows,
              'verified': all(row['verified'] for row in rows)}
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))
    if not result['verified']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
