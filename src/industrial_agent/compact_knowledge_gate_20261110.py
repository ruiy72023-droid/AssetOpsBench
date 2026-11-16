"""Narrow diagnostic gate: real read IDs, no invented or confirmed root cause.

This is not a semantic proof that every statement is supported. Independent
source-content review is required before starting the workorder case.
"""
import json
from .schemas import ExpertResult

def validate(raw, trace):
    data=json.loads(raw) if isinstance(raw,str) else raw
    result=ExpertResult.model_validate(data).model_dump()
    reads={x.get('result',{}).get('id') for x in trace
           if x.get('kind')=='tool_result' and x.get('role')=='knowledge' and x.get('name')=='read_evidence'}
    reads.discard(None)
    direct={x.get('result',{}).get('evidence_id') for x in trace
            if x.get('kind')=='tool_result' and x.get('role')=='knowledge'
            and x.get('name') in {'search_fault_docs','get_failure_modes'}}
    direct.discard(None)
    ids=result['evidence_ids']
    if not ids or not reads or not set(ids)<=(reads|direct):raise ValueError('citations must be actual read or direct tool evidence IDs')
    if not result['gaps']:raise ValueError('material missing verification must be explicit')
    text=result['summary']+' '.join(result['gaps'])
    if '根因' not in text or not any(x in text for x in ('未确认','未验证','尚未','无法确认')):raise ValueError('unconfirmed root cause must be explicit')
    if any(s in text for s in ('根因已确认','已确认根因','确认根因为','已证实根因','故障根因为')):raise ValueError('confirmed root cause claim forbidden')
    if any(h['status']!='candidate' or not set(h['support_ids'])<=reads or not set(h['contradict_ids'])<=reads for h in result['hypotheses']):raise ValueError('candidate hypotheses must cite read evidence')
    proposal=result['proposal']
    if result['execution'] is not None:raise ValueError('knowledge case cannot execute')
    if proposal is not None:
        markers=[proposal[k] for k in ('kind','authorized_kind','type') if k in proposal]
        if not markers or any(v not in ('draft','textual_draft') for v in markers):raise ValueError('knowledge case may only provide a draft')
    return result
