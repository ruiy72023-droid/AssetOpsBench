"""State-bound workorder delegations; gateway remains final effect authority.

The typed intent and tool allowlist are authoritative.  A small conservative
text check catches common direct contradictions but is not a natural-language
safety proof; wording outside the lexicon may pass. No approval is granted here.
"""
import copy,re
from datetime import datetime,timezone
from .state.store import digest
from .state.planning import validate_provenance

INTENTS=('read_or_propose','execute_workorder','execute_control_plan')
WORKORDER_NEXT_TRANSITION = {'WAPPR': 'approve_workorder', 'APPR': 'start_workorder',
                             'INPRG': 'close_workorder'}
COMMON={'sim_read_state','list_workorders','read_evidence','submit_expert_result'}
ALLOWED={'read_or_propose':COMMON|{'propose_workorder','propose_control_plan'},
         'execute_workorder':COMMON|{'execute_workorder'},
         'execute_control_plan':COMMON|{'execute_control_plan'}}

def _not_expired(grant):
    value=grant.get('expires_at')
    if value:
        try:
            stamp=datetime.fromisoformat(value)
            if stamp.tzinfo is None or stamp<=datetime.now(timezone.utc):raise PermissionError('approval expired or lacks timezone')
        except (ValueError,TypeError) as error:raise PermissionError('invalid approval expiration') from error

def _validate_instruction(intent,text):
    # Conservative UX guard only; actual safety relies on typed intent/tool and gateway.
    normalized=text.lower()
    # Completed-action facts are not commands to repeat the action. Remove
    # only the bounded past-tense verb phrase; leave its arguments and every
    # separate imperative visible to the conservative contradiction check.
    normalized=re.sub(r'已(?:经)?(?:(?:全部|成功|实际)\s*){0,3}执行(?:成功|完成)?',
                      'past_execution_fact',normalized)
    normalized=re.sub(r'\b(?:has|have|had)\s+(?:already\s+)?been\s+(?:successfully\s+)?executed\b',
                      'past_execution_fact',normalized)
    normalized=re.sub(r'\balready\s+executed\b','past_execution_fact',normalized)
    # Confirmation can be described with an adverb without asking this
    # expert to authorize anything. Exact live grants are still checked below.
    approval_modifiers=r'(?:(?:精确|准确|正式|用户|协调者|协调器)\s*){0,3}'
    normalized=re.sub(r'已(?:经)?(?:获(?:得)?)?'+approval_modifiers+r'批准',
                      'previous_confirmation_fact',normalized)
    # A second negator can reverse the prohibition; do not erase it as a
    # simple "not execute" phrase later in the conservative text check.
    if intent=='read_or_propose' and re.search(
        r"\b(?:cannot|can\s+not|can't|must\s+not|mustn't|should\s+not|shouldn't|may\s+not)"
        r"\s+(?:not|never)\s+(?:be\s+)?(?:execute(?:d)?|run|appl(?:y|ied))\b", normalized):
        raise PermissionError('read_or_propose cannot instruct execution through double negation')
    # Remove only an explicit negative modal and its one execution verb.
    # Keep the rest of the clause: a separate command, approval request or
    # imperative following a conjunction must still be rejected below.
    # This covers active/passive prohibitions, not one task's exact sentence.
    normalized=re.sub(
        r"\b(?:cannot|can\s+not|can't|must\s+not|mustn't|should\s+not|shouldn't|may\s+not)"
        r"\s+(?:be\s+)?(?:execute(?:d)?|run|appl(?:y|ied))\b",
        'prohibited_effect', normalized)
    # An already-approved adjective and the workorder business-effect name are
    # not a request for this expert to grant coordinator approval. Typed mode,
    # exact target binding and the gateway remain the authority.
    normalized=re.sub(r'(?<![a-z])approve_workorder(?![a-z])','workorder_business_effect',normalized)
    normalized=re.sub(r'(?<![a-z0-9_])approved_plan(?![a-z0-9_])','current_control_plan',normalized)
    # Business-state descriptions and explicit future passive clauses are not
    # requests for this expert to authorize itself. Separate imperatives remain.
    if 'workorder_business_effect' in normalized and re.search(r'起草|提案|提出|\b(?:draft|propose|proposal)\b', normalized):
        normalized=re.sub(r'(?:将|把)\s*(?:该|此|当前)?\s*工单\s*批准为\s*appr(?![a-z0-9_])', 'workorder_state_transition', normalized)
    normalized=normalized.replace('需等批准后', 'after_external_confirmation')
    normalized=re.sub(r'\bso it can be approved and executed before\b', 'for_a_later_phase_before', normalized)
    normalized=re.sub(r'\bapproved\b','previously_confirmed',normalized)
    # A complete numeric fact clause describes a previous user confirmation;
    # it does not ask the expert to approve. Require clause boundaries so
    # imperatives such as "请用户批准为8.0" retain their approval verb.
    normalized=re.sub(r'(^|[（(，,；;。])用户批准为\s*[+-]?\d+(?:\.\d+)?(?=\s*[）),，；;。]|$)',
        r'\1user_confirmation_numeric_fact',normalized)
    # Purpose of a draft, with the approving actor explicitly external to this
    # expert. Keep actual imperatives (including asking that actor) detectable.
    normalized=re.sub(r'供(?:用户|协调者|协调器)'+approval_modifiers+r'(?:批准|审批)','external_review',normalized)
    normalized=re.sub(r'(?:等待|等候|待)(?:用户|协调者|协调器)(?:批准|审批)','external_review',normalized)
    normalized=re.sub(r'\bfor (?:the )?(?:user|coordinator) approval\b','external_review',normalized)
    # A clause saying a draft NEEDS external approval is not a request for
    # this expert to grant/request that approval. Only recognize the bounded
    # declarative clause; later imperatives remain subject to all checks.
    if re.search(r'起草|草案|提案|提出|\b(?:draft|propose|proposal)\b', normalized):
        normalized=re.sub(r'(^|[，,。.;；\n])\s*(?:(?:本|该|此)?(?:具体)?(?:方案|提案))?需(?:要)?用户批准(?:后执行)?(?=[，,。.;；!?！？\n]|$)',
                          r'\1external_review_precondition',normalized)
        normalized=normalized.replace('交用户批准','for_external_review')
    normalized=re.sub(r'\bdo not execute or approve(?=[,.;!?\n]|$)',
                      'prohibited_effect_and_authorization',normalized)
    # A temporal phase in a proposed verification procedure is not an
    # imperative to execute now. Any separate execution imperative remains.
    normalized=normalized.replace('执行后','post_execution_phase')
    # A prohibition governs the whole explicit action list, including the
    # final alternative. Stop at a clause boundary; separate imperatives remain.
    prohibited_action=r'(?:申请(?:执行)?批准|请求(?:执行)?批准|写入|执行|启停|批准|审批)'
    prohibited_list=(r'(?:禁止|不得|不要|勿)(?:任何|一切)?'+prohibited_action+
        r'(?:(?:、|或者|或|以及|和|及)'+prohibited_action+r')*(?=[，,。.;；!?！？\n]|$)')
    normalized=re.sub(prohibited_list,'prohibited_action_list',normalized)
    for phrase in ('不得执行','不要执行','不执行','禁止执行','勿执行','不批准','不得批准','不要批准','禁止批准','未批准','已批准','等待批准','待批准','not execute','do not execute','not approve','do not approve','already approved','already-approved','awaiting approval'):
        normalized=normalized.replace(phrase,' ')
    if re.search(r'批准|授予授权|审批并|approve|authorize|authorise|\b(?:request|obtain|ask for) (?:the )?(?:user|coordinator) approval\b',normalized):
        raise PermissionError('workorder expert cannot grant or request coordinator approval')
    if intent=='read_or_propose' and re.search(r'执行|实施|推进执行|execute|\brun\b|apply the plan',normalized):
        raise PermissionError('read_or_propose cannot instruct execution')


DRAFT_WORDING_POLICY='scoped_future_draft_v1_20261118'

def scoped_draft_text(text):
    """Normalize bounded proposal/future clauses; never grant tools or consent."""
    if not re.search(r'起草|草案|提案|提出|\b(?:draft|propose|proposal)\b',text,re.I):return text
    # Explicit immediate requests remain contradictions even inside an otherwise
    # future-scoped sentence. The typed read-only tool allowlist also applies.
    immediate=r'(?:请(?:你|专家|用户|协调者|协调器)?|立即|现在|马上|直接|立刻)\s*(?:执行|实施|批准|审批|授予授权)'
    if re.search(immediate,text):return text
    normalized=re.sub(r'提出(?:需先)?执行([^，,。.;；\n]{1,160}?)的(?:具体)?(?:控制|维护|检查)?方案',
                      'proposed_plan_contents',text)
    normalized=re.sub(r'(^|[，,。.;；\n])\s*(?:方案)?需(?:先)?(?:获得|取得)?(?:用户|协调者|协调器)?批准(?=[，,。.;；!?！？\n]|$)',
                      r'\1external_review_precondition',normalized)
    normalized=re.sub(r'(^|[，,。.;；\n])\s*(?:待|经)(?:用户|协调者|协调器)?批准后(?:再)?(?:执行|实施)[^，,。.;；\n]*',
                      r'\1future_plan_phase',normalized)
    return normalized

def validate_delegation(state,action,*,wording_policy=None):
    """Reject ambiguous mode, missing binding and stale/expired approval before delegation."""
    intent=action.workorder_intent
    if intent not in INTENTS:raise ValueError('delegate_workorder requires explicit workorder_intent')
    if action.operation_id is not None:raise ValueError('operation_id belongs to verify/retry, not workorder delegation')
    if wording_policy not in {None,DRAFT_WORDING_POLICY}:raise ValueError('unknown draft wording policy')
    text=action.instruction or ''
    if wording_policy==DRAFT_WORDING_POLICY and intent=='read_or_propose':text=scoped_draft_text(text)
    _validate_instruction(intent,text)
    if intent=='read_or_propose':
        if action.proposal_id is not None:raise ValueError('read_or_propose does not bind an execution proposal')
        return {'intent':intent,'proposal_id':None,'proposal_hash':None}
    if state.get('lifecycle')!='RUNNING':raise PermissionError('inactive task')
    if intent=='execute_workorder':
        p=state.get('proposal') or {};grant=state.get('approval') or {};payload=p.get('payload') or {}
        if not p or action.proposal_id!=p.get('id'):raise PermissionError('execution requires exact current workorder proposal ID; execute_workorder cannot execute a control plan or its hash. Control plans use execute_control_plan with proposal_id=control_plan, and still require a current exact approval. No effect was executed.')
        if digest({k:v for k,v in p.items() if k!='hash'})!=p.get('hash'):raise PermissionError('workorder proposal hash invalid')
        if payload.get('asset_id')!=state.get('asset_id') or payload.get('action') not in state.get('permissions',[]):raise PermissionError('workorder exceeds asset or permission')
        if (not grant or grant.get('revoked') is not False or grant.get('proposal_id')!=p.get('id') or grant.get('proposal_version')!=p.get('version') or grant.get('proposal_hash')!=p.get('hash') or grant.get('goal_version')!=state.get('goal_version') or payload.get('action') not in grant.get('allowed_effects',[])):raise PermissionError('workorder approval absent or not bound to current proposal')
        _not_expired(grant);validate_provenance(state,p['hash']);return {'intent':intent,'proposal_id':p['id'],'proposal_hash':p['hash']}
    p=state.get('approved_plan') or {};grant=state.get('plan_approval') or {}
    if action.proposal_id!='control_plan' or not p:raise PermissionError('execution requires exact control_plan identifier')
    if digest({k:v for k,v in p.items() if k!='hash'})!=p.get('hash'):raise PermissionError('control plan hash invalid')
    steps=p.get('steps')
    if not isinstance(steps,list) or not steps or any(not isinstance(x,dict) or not str(x.get('action','')).startswith('sim_') for x in steps):raise PermissionError('invalid control plan steps')
    if p.get('asset_id')!=state.get('asset_id') or not set(x['action'] for x in steps).issubset(state.get('permissions',[])):raise PermissionError('control plan exceeds asset or permissions')
    if not grant or grant.get('revoked') is not False or grant.get('plan_hash')!=p.get('hash') or grant.get('goal_version')!=state.get('goal_version'):raise PermissionError('control approval absent or not bound to current plan')
    _not_expired(grant);validate_provenance(state,p['hash']);return {'intent':intent,'proposal_id':'control_plan','proposal_hash':p['hash']}

def narrow_tools(tools,binding):
    intent=binding['intent'];selected=[copy.deepcopy(t) for t in tools if t['function']['name'] in ALLOWED[intent]]
    if intent!='read_or_propose':
        name=intent;matches=[t for t in selected if t['function']['name']==name]
        if len(matches)!=1:raise PermissionError('bound execution tool unavailable after permission filtering')
        field='proposal_id' if intent=='execute_workorder' else 'plan_hash';value=binding['proposal_id'] if intent=='execute_workorder' else binding['proposal_hash']
        matches[0]['function']['parameters']['properties'][field]={'type':'string','enum':[value]}
    return selected
