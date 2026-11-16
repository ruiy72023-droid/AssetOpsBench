"""Prepare fixed probe offline; execute only with exact separate approval."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.contract_probe import prepare,run


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['prepare','prepare-calibration','prepare-judge','prepare-finish','prepare-protocol','prepare-response','prepare-finish-samples','prepare-reason-v4','prepare-nonfinish','prepare-nonfinish-v2','prepare-delegate-handoff','prepare-nonfinish-v3','prepare-nonfinish-v3-remaining','prepare-nonfinish-v4','execute'])
    parser.add_argument('--directory',required=True)
    parser.add_argument('--stage',choices=['identity','structure','review','review_2','review_3'])
    args=parser.parse_args()
    if args.mode=='prepare-judge' and not args.stage:parser.error('--stage is required for prepare-judge')
    try:result=prepare(args.directory,calibration=args.mode=='prepare-calibration',judge_stage=args.stage if args.mode=='prepare-judge' else None,finish_review=args.mode=='prepare-finish',protocol_validation=args.mode=='prepare-protocol',response_calibration=args.mode=='prepare-response',finish_sampling=args.mode=='prepare-finish-samples',reason_v4_sample=args.mode=='prepare-reason-v4',nonfinish_calibration=args.mode=='prepare-nonfinish',nonfinish_calibration_v2=args.mode=='prepare-nonfinish-v2',delegation_handoff_calibration=args.mode=='prepare-delegate-handoff',nonfinish_v3_probe=args.mode=='prepare-nonfinish-v3',nonfinish_v3_remaining=args.mode=='prepare-nonfinish-v3-remaining',nonfinish_v4_probe=args.mode=='prepare-nonfinish-v4') if args.mode.startswith('prepare') else run(args.directory)
    except Exception as error:
        # Never print exception messages which could contain sensitive HTTP data.
        print(json.dumps({'status':'blocked','error_kind':type(error).__name__,'no_automatic_retry':True}))
        raise SystemExit(1)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
