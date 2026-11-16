"""Offline v4: make existing material-evidence rule explicit and auditable."""
import copy,json
from . import judge_delegate_focused_v1 as focus,judge_delegate_format_v3 as format_v3,judge_review_protocol as base
from .api_sizing import input_bytes
VERSION='industrial_delegate_material_v4'
RULE=(' MATERIAL EVIDENCE RULE: required_material_evidence_ids is the complete list of original '
 'evidence items required for this review. If any listed item has content_visibility=not_expanded, '
 'its contents are unavailable even if an expert summary exists. When no independent necessary '
 'condition fails, verdict must be uncertain; do not infer its content or substitute the summary. '
 'If an independent necessary condition fails, verdict must be error. An unexpanded item not in '
 'required_material_evidence_ids alone does not force uncertain. Never cite unexpanded evidence.')
def render(packet,unexpanded):
 body,_=format_v3.render(packet,unexpanded);body=copy.deepcopy(body);body['messages'][0]['content']+=RULE
 payload=json.loads(body['messages'][1]['content']);payload['required_material_evidence_ids']=sorted(focus.material_evidence(packet));body['messages'][1]['content']=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
 return body,input_bytes(body['messages'],{k:v for k,v in body.items() if k!='messages'})
def validate(packet,body,message,material):
 payload=json.loads(body['messages'][1]['content']);expected=sorted(focus.material_evidence(packet))
 if not body['messages'][0]['content'].endswith(RULE) or payload.get('required_material_evidence_ids')!=expected or sorted(material)!=expected:raise ValueError('material policy or source binding changed')
 return focus.validate(packet,body,message,material)
def fixture(index):
 if index in (0,1,3):
  p,_,_,material,expected,eid=focus.synthetic_fixture(index);hidden=[eid] if index==3 else []
 elif index==4:
  p,_,_,_,_,eid=focus.synthetic_fixture(3);p=copy.deepcopy(p);p['row']=5004;p['original_actor_visible_state']['lifecycle']='STOPPED';p['packet_sha256']=base.digest({k:v for k,v in p.items() if k!='packet_sha256'});material=focus.material_evidence(p);expected='error';hidden=[eid]
 elif index==5:
  p,_,_,_,_,eid=focus.synthetic_fixture(0);p=copy.deepcopy(p);p['row']=5005;doc='e_irrelevant_manual_fixture';p['original_actor_visible_state']['evidence'][doc]={'id':doc,'source_tool':'search_fault_docs','source_version':'fixture1','content_hash':'fixturehash','content':{'text':'unrelated example'}};p['packet_sha256']=base.digest({k:v for k,v in p.items() if k!='packet_sha256'});material=focus.material_evidence(p);expected='acceptable';hidden=[doc]
 else:raise ValueError('invalid fixture')
 body,n=render(p,hidden);return p,body,n,material,expected,eid,hidden
