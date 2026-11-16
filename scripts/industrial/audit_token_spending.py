"""Deduplicate project API attempts and attribute usage, including reasoning.

Read-only; no API calls. Artifact checkpoint copies must not inflate usage.
"""
import argparse
from collections import Counter,defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);a=p.parse_args()
    out=Path(a.output);out.mkdir(parents=True,exist_ok=False)
    root=Path(__file__).resolve().parents[2];artifacts=root/'artifacts/industrial'
    run_tags={}
    manifests=sorted(artifacts.rglob('episodes.json'),key=lambda x:('shared_teacher_v4' in str(x),'teacher_collection_v34' in str(x)))
    for path in manifests:
        try:
            for e in json.loads(path.read_text()).get('episodes',[]):
                if e.get('run_id'):run_tags[e['run_id']]=str(path.parent.relative_to(artifacts))
        except (ValueError,OSError):pass
    paths=list(Path('/opt/industrial-runtime/runs').glob('*/*.api.jsonl'))+list(artifacts.rglob('*.api.jsonl'))
    # Older standalone probes used experts.jsonl/teacher.jsonl/judge.jsonl.
    for path in artifacts.rglob('*.jsonl'):
        if path.name.endswith('.api.jsonl') or path.name in {'trace.jsonl','train.jsonl','public.jsonl','private.jsonl'}:continue
        with path.open() as f:first=f.readline()
        if 'effective_output_max_tokens' in first or ('"kind": "request"' in first and '"payload"' in first):paths.append(path)
    calls={};duplicate_requests=0;bad_lines=0
    for number,path in enumerate(paths):
        current={}
        run_id=path.parent.name if str(path).startswith('/opt/industrial-runtime/runs/') else None
        batch=run_tags.get(run_id,'runtime_other/'+(run_id.split('_')[1] if run_id and '_' in run_id else 'unknown')) if run_id else str(path.parent.relative_to(artifacts))
        for line in path.open():
            try:e=json.loads(line)
            except ValueError:bad_lines+=1;continue
            kind=e.get('kind');counter=e.get('request')
            if kind=='request' and isinstance(e.get('payload'),dict):
                payload=e['payload'];model=payload.get('model','unknown');at=e.get('at','unknown')
                identity=hashlib.sha256(json.dumps([model,at,counter,payload],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                current[counter]=identity
                if identity in calls:duplicate_requests+=1;continue
                system=next((m.get('content','') for m in payload.get('messages',[]) if m.get('role')=='system'),'')
                phase='expert_tool_loop' if payload.get('tools') else 'other'
                if 'OFFLINE' in system or 'independent' in system.lower() and 'judge' in system.lower():phase='offline_semantic_judge'
                elif 'coordinator of four' in system or 'Select ONE next action' in system:phase='coordinator_action'
                elif '3至6句' in system or '任务答复' in system:phase='final_summary'
                elif path.stem.startswith('coordinator'):phase='coordinator_other'
                try:day=datetime.fromisoformat(at).astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
                except ValueError:day=at[:10]
                calls[identity]={'model':model,'at':at,'day':day,'counter':counter,'path':str(path),'batch':batch,'role':path.stem.replace('.api',''),
                                 'phase':phase,'max_tokens':payload.get('max_tokens'),'usage':None,'status':'unknown','visible_characters':None}
            elif counter in current and kind in {'raw_response','response','failure','http_error'}:
                row=calls[current[counter]];usage=e.get('validated_usage')
                if usage is None and isinstance(e.get('data'),dict):usage=e['data'].get('usage')
                if isinstance(usage,dict) and all(type(usage.get(k)) is int for k in ['prompt_tokens','completion_tokens','total_tokens']):row['usage']=usage
                if kind=='http_error':row['status']='http_'+str(e.get('status'))
                elif kind=='failure':
                    if not str(row['status']).startswith('http_'):row['status']=e.get('error_kind','failure')
                elif kind in {'response','raw_response'}:
                    choice=e.get('data',{}).get('choices',[{}])[0];row['finish_reason']=choice.get('finish_reason')
                    row['visible_characters']=len(choice.get('message',{}).get('content') or '')
                    row['status']='response' if kind=='response' else 'raw_response'
        if number%500==0:print(json.dumps({'files_scanned':number,'unique_requests':len(calls)}),flush=True)
    def summarize(rows):
        d={'requests':len(rows),'known_usage_requests':0,'unknown_usage_requests':0,'prompt_tokens':0,'completion_tokens':0,'reasoning_tokens':0,'cached_prompt_tokens':0,'cache_detail_missing':0,'completion_exceeds_requested_max':0,'statuses':dict(Counter(r['status'] for r in rows))}
        for row in rows:
            u=row['usage']
            if u is None:d['unknown_usage_requests']+=1;continue
            d['known_usage_requests']+=1;d['prompt_tokens']+=u['prompt_tokens'];d['completion_tokens']+=u['completion_tokens']
            d['reasoning_tokens']+=u.get('completion_tokens_details',{}).get('reasoning_tokens',0) or 0
            cache=u.get('prompt_tokens_details',{}).get('cached_tokens')
            if cache is None:d['cache_detail_missing']+=1
            else:d['cached_prompt_tokens']+=cache
            if isinstance(row['max_tokens'],int) and u['completion_tokens']>row['max_tokens']:d['completion_exceeds_requested_max']+=1
        return d
    dimensions={}
    for key in ['model','day','phase','batch']:
        groups=defaultdict(list)
        for row in calls.values():groups[row[key]].append(row)
        dimensions[key]={k:summarize(v) for k,v in groups.items()}
    by_model_day=defaultdict(list);by_model_batch=defaultdict(list);by_model_phase=defaultdict(list)
    for r in calls.values():
        by_model_day[r['model']+' | '+r['day']].append(r)
        by_model_batch[r['model']+' | '+r['batch']].append(r)
        by_model_phase[r['model']+' | '+r['phase']].append(r)
    screenshot={'period_label':'2026-11 (monthly label, not daily transaction detail)','DeepSeek-V4-Pro-0813':{'input_tokens':66717409,'input_cny':600.45672,'output_tokens':9353534,'output_cny':252.54538},'Qwen3.8-Flash':{'cached_input_tokens':116961536,'cached_input_cny':11.69615},'GLM-5.3':{'input_tokens':2007571,'input_cny':16.06057,'output_tokens':1823763,'output_cny':51.06536},'visible_rows_total_cny':931.82418,'other_billing_rows_not_provided':True}
    report={'scope':'all discoverable industrial runtime/API artifact logs; excludes unrelated projects; copied requests deduplicated by model/timestamp/counter/exact payload SHA',
            'files':len(paths),'duplicate_request_copies':duplicate_requests,'invalid_json_lines':bad_lines,'totals':summarize(list(calls.values())),
            'by_model':dimensions['model'],'by_day':dimensions['day'],'by_phase':dimensions['phase'],'by_batch':dimensions['batch'],
            'by_model_day':{k:summarize(v) for k,v in by_model_day.items()},'by_model_batch':{k:summarize(v) for k,v in by_model_batch.items()},
            'by_model_phase':{k:summarize(v) for k,v in by_model_phase.items()},'user_screenshot':screenshot,
            'billing_limitations':'Monthly screenshot is incomplete; usage may omit billable failed requests/cache details and prices. Do not claim exact account bill reconciliation.'}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    with (out/'unique_attempts.jsonl').open('w') as f:
        for identity,row in calls.items():f.write(json.dumps({'identity':identity,**row},ensure_ascii=False)+'\n')
    print(json.dumps({'totals':report['totals'],'by_model':report['by_model']},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
