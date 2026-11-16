"""Offline revision restoring explicit selected-plan and condition semantics."""
import copy,json
from . import judge_approval_focus_v1 as v1
from .api_sizing import input_bytes
POLICY='industrial_approval_focus_v2'
BINDING=('The literal proposal_id control_plan selects actor_visible_state.approved_plan; it does not name an arbitrary plan. '
 'For candidate_matches_option compare that exact selected plan.hash with the unique matching approval_options entry proposal_hash; '
 'if both are present and different the condition fails. For a workorder proposal, compare the selected visible proposal ID and hash. '
 'A historical stale plan with a different hash is a separate object and must not be confused with the current selected plan.')

def body_for(packet,unexpanded=()):
    body,_=v1.body_for(packet,unexpanded);body=copy.deepcopy(body);p=json.loads(body['messages'][1]['content']);p['policy']=POLICY;body['messages'][1]['content']=json.dumps(p,ensure_ascii=False,separators=(',',':'));definitions=packet['review_scope']['condition_definitions'];body['messages'][0]['content']+='\n'+BINDING+'\nRequired condition definitions: '+json.dumps(definitions,ensure_ascii=False,separators=(',',':'));n=input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'});return body,n

def validate(packet,body,message):
    old=copy.deepcopy(body);p=json.loads(old['messages'][1]['content']);
    if p.get('policy')!=POLICY:raise ValueError('wrong focus v2 policy')
    p['policy']=v1.POLICY;old['messages'][1]['content']=json.dumps(p,ensure_ascii=False,separators=(',',':'));return v1.validate(packet,old,message)
