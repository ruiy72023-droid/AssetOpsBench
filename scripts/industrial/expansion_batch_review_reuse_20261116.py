"""Later batches reuse the first batch's exact verified reviewer calibration.

Keep first-batch source files immutable. Admission, consent, actual receipts and
whole-episode rules are the same audited implementation used for batch one.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expansion_batch_review_20261116 as driver
import prepare_expansion_review_reuse_20261116 as source

driver.source = source

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=['prepare', 'review', 'close'])
    p.add_argument('--batch', type=int, required=True, choices=range(2, 8))
    args = p.parse_args()
    result = {'prepare': driver.prepare, 'review': driver.execute_review, 'close': driver.close}[args.mode](args.batch)
    print(json.dumps(result, ensure_ascii=False), flush=True)
