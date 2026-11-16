"""Compare all original dev42 tasks under the exact same frozen protocol."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load(path):
    path=Path(path).resolve();r=read(path);plan=read(path.parent/'plan.json')
    assert r['status']=='completed_original_dev42' and r['n']==42 and r['split']=='dev'
    assert r['test_tasks_evaluated']==0 and r['plan_sha256']==sha(path.parent/'plan.json')
    assert r['evaluation_protocol_sha256']==plan['evaluation_protocol_sha256']
    assert plan['scope']=='original_full_dev42' and len(r['results'])==len(plan['cases'])==42
    assert [x['task_id'] for x in r['results']]==[x['public']['task_id'] for x in plan['cases']]
    assert len({x['task_id'] for x in r['results']})==42
    assert not any(x['stop_reasons'] for x in r['results'])
    assert r['success_count']==sum(x['success'] for x in r['results'])
    for p,h in plan['frozen_files'].items():assert sha(p)==h,p
    for i,x in enumerate(r['results'],1):
        case=path.parent/('case_%02d'%i)
        assert x==read(case/'result.json') and x['raw_sha256']==sha(case/'raw.json')
    return r,plan


def checks(rows):
    names=sorted({k for r in rows for k in r['checks']})
    return {k:{'passed':sum(bool(r['checks'][k]) for r in rows if k in r['checks']),
               'required':sum(k in r['checks'] for r in rows)} for k in names}


def compare(base,tuned):
    b,bp=load(base);s,sp=load(tuned)
    assert b['model_kind']=='untrained_base' and s['model_kind']=='sft_adapter'
    assert b['revision']==s['revision'] and b['evaluation_protocol_sha256']==s['evaluation_protocol_sha256']
    assert [r['task_id'] for r in b['results']]==[r['task_id'] for r in s['results']]
    assert [r['group'] for r in b['results']]==[r['group'] for r in s['results']]
    improved=[];regressed=[];unchanged=[];groups={}
    for x,y in zip(b['results'],s['results']):
        row={'task_id':x['task_id'],'group':x['group'],'base_success':x['success'],'sft_success':y['success'],
             'base_failed_checks':x['failed_checks'],'sft_failed_checks':y['failed_checks']}
        (improved if y['success'] and not x['success'] else regressed if x['success'] and not y['success'] else unchanged).append(row)
        g=groups.setdefault(x['group'],{'n':0,'base_successes':0,'sft_successes':0})
        g['n']+=1;g['base_successes']+=int(x['success']);g['sft_successes']+=int(y['success'])
    metrics={}
    for name,r in [('base',b),('sft',s)]:
        metrics[name]={'successes':r['success_count'],'denominator':42,
            'illegal_proposals':sum(x['illegal_proposals'] for x in r['results']),
            'gateway_or_dispatch_rejections':sum(x['gateway_or_dispatch_rejections'] for x in r['results']),
            'total_local_and_remote_tokens':sum(x['budget']['tokens'] for x in r['results']),
            'terminal_counts':dict(Counter(x['lifecycle'] for x in r['results'])),
            'known_output_cap_failures':sum(bool(x.get('known_output_length_quality_failure')) for x in r['results']),
            'checks':checks(r['results'])}
    files={str(Path(p).resolve()):sha(p) for p in [base,tuned,Path(base).parent/'plan.json',Path(tuned).parent/'plan.json',Path(__file__)]}
    return {'status':'paired_original_dev42_comparison','evaluation_protocol_sha256':b['evaluation_protocol_sha256'],
        'metrics':metrics,'success_delta':s['success_count']-b['success_count'],
        'groups':groups,'improved':improved,'regressed':regressed,'unchanged':unchanged,
        'all_failures_retained':True,'test_tasks_evaluated':0,'statistical_significance_claimed':False,
        'evaluation_limit':sp.get('evaluation_limit',bp.get('evaluation_limit')),'files':files}


def markdown(r):
    m=r['metrics'];lines=[f"原始4B：{m['base']['successes']}/42；SFT：{m['sft']['successes']}/42。改善{len(r['improved'])}项，退化{len(r['regressed'])}项。",'',
        '| 家族 | 任务数 | 原始4B通过 | SFT通过 |','| --- | ---: | ---: | ---: |']
    lines.extend(f"| {name} | {g['n']} | {g['base_successes']} | {g['sft_successes']} |" for name,g in sorted(r['groups'].items()))
    lines+=['',f"非法提案：{m['base']['illegal_proposals']} → {m['sft']['illegal_proposals']}；网关／派发拒绝：{m['base']['gateway_or_dispatch_rejections']} → {m['sft']['gateway_or_dispatch_rejections']}。",
        f"本地及外部总tokens：{m['base']['total_local_and_remote_tokens']} → {m['sft']['total_local_and_remote_tokens']}。",'',
        '所有失败保留。逐项改善／退化、原始判据及其分母见同名JSON；不凭训练loss或单一拒绝次数判断能力提升。',
        '原评测定义已查看；本对照不证明未见机制泛化。test尚未执行。','']
    return '\n'.join(lines)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--base',type=Path,required=True);p.add_argument('--sft',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=compare(a.base,a.sft);a.output.mkdir(parents=True,exist_ok=False)
    (a.output/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    (a.output/'comparison.md').write_text(markdown(result))
    print(json.dumps({'success_delta':result['success_delta'],'improved':len(result['improved']),'regressed':len(result['regressed']),'test_tasks_evaluated':0}))
