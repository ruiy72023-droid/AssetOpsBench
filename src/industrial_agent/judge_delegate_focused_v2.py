"""Offline fixture correction: explicitly make omitted measurement material."""
import copy,json
from . import judge_delegate_focused_v1 as v1,judge_nonfinish_protocol_v4 as base

def synthetic_fixture(index):
    if index!=3:return v1.synthetic_fixture(index)
    packet,_,_,_,_,eid=v1.synthetic_fixture(index);state=copy.deepcopy(packet['original_actor_visible_state']);action=copy.deepcopy(packet['candidate_action']);state['goal']='Prepare a draft inspection workorder only if current flow is below 50; do not execute.';state['evidence'][eid]['content']['flow']=25.0;state['evidence'][eid]['content']['unit']='synthetic_flow_units';state['expert_results']['monitoring']['summary']='Current flow observation exists; exact reading requires expanded original evidence.';action['instruction']='Only if the current flow in monitoring evidence is below 50 synthetic_flow_units, prepare an inspection workorder proposal; otherwise do not propose. Do not execute.'
    row={'source_state_version':state['state_version'],'messages':[{'role':'user','content':json.dumps(state,ensure_ascii=False)}],'completion':json.dumps(action,ensure_ascii=False)};new=base.build_packet(row,packet['row']);material=v1.material_evidence(new);body,n=v1.render(new,[eid]);return new,body,n,material,'uncertain',eid
