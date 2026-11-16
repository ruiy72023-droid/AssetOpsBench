"""Versioned higher-output-budget rechecks of truncated offline Judge calls.

The original audit, attempts, token costs and failures remain unchanged. Only
known output truncations get this independent retry, with the identical prompt.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

from jsonschema import validate
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.api_config import MODELS
from industrial_agent.provider import Provider
from industrial_agent.spending import control as spending_preflight
from audit_teacher_semantics import SCHEMA


def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    raise SystemExit('32K output escalation retired by user cost policy; no old queue resume or automatic output expansion.')
    p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--output',required=True)
    p.add_argument('--parent-pid',type=int,required=True);p.add_argument('--max-new-tokens',type=int,default=32768);p.add_argument('--resume',action='store_true');a=p.parse_args()
    if a.max_new_tokens<=16384:raise ValueError('this recheck requires an explicitly increased output budget')
    spending_preflight()  # fail before queue creation when project API is paused
    source=Path(a.source);out=Path(a.output);out.mkdir(parents=True,exist_ok=a.resume)
    while True:
        summary=json.loads((source/'summary.json').read_text());overrides={}
        for key in summary['errors']:
            path=source/(key+'.json');old=json.loads(path.read_text());dest=out/(key+'.json')
            if not dest.exists():
                events=[json.loads(x) for x in (source/(key+'.api.jsonl')).read_text().splitlines()]
                truncated=any(e['kind']=='raw_response' and e['data']['choices'][0].get('finish_reason')=='length' for e in events)
                if old['error_kind']!='IncompleteResponseError' or not truncated:continue
                request=next(e['payload'] for e in events if e['kind']=='request')
                provider=Provider(MODELS['judge'],out/(key+'.api.jsonl'),max_tokens=a.max_new_tokens)
                result={'key':key,'rows':old['rows'],'data_sha256':old['data_sha256'],'original_result_sha256':sha(path),
                        'request_messages_sha256':hashlib.sha256(json.dumps(request['messages'],ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
                        'previous_output_budget':request['max_tokens'],'output_budget':a.max_new_tokens,
                        'reason':'known output length truncation; original result and usage preserved'}
                try:
                    message,usage=provider.chat(request['messages'],response_format={'type':'json_object'})
                    judgment=json.loads(message['content']);validate(judgment,SCHEMA)
                    if sorted(judgment['reviewed_rows'])!=old['rows'] or any(x['row'] not in old['rows'] for x in judgment['issues']):raise ValueError('Judge row coverage mismatch')
                    result.update(status='reviewed',judgment=judgment,usage=usage)
                except Exception as error:result.update(status='error',error_kind=type(error).__name__,usage=provider.last_usage)
                dest.write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({'key':key,'status':result['status'],'output_budget':a.max_new_tokens}),flush=True)
            if dest.exists():overrides[key]=json.loads(dest.read_text())
        successful={k:r for k,r in overrides.items() if r['status']=='reviewed'}
        combined={k:v for k,v in summary.items() if k not in {'issues','errors','reviewed_rows'}}
        combined.update(source=str(source),recheck=str(out),original_failures_preserved=True,
                        reviewed_rows=summary['reviewed_rows']+sum(len(r['rows']) for r in successful.values()),
                        errors=[key for key in summary['errors'] if key not in successful],
                        issues=summary['issues']+[x for r in successful.values() for x in r['judgment']['issues']],
                        accepted=False,acceptance='source-grounded adjudication still required; never infer acceptance from a Judge call')
        (out/'combined_summary.json').write_text(json.dumps(combined,ensure_ascii=False,indent=2))
        proc=Path('/proc')/str(a.parent_pid)
        alive=proc.exists() and (proc/'stat').read_text().split()[2]!='Z'
        if summary['complete'] or not alive:break
        if b'audit_teacher_semantics.py' not in (proc/'cmdline').read_bytes():raise ValueError('parent audit PID identity changed')
        time.sleep(30)


if __name__=='__main__':main()
