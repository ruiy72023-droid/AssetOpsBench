import copy
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/industrial'))
from verl_conversation import aligned_extension,state_patch


def apply_patch(document,operations):
    """Independent JSON-pointer application, used to check lossless deltas."""
    result=copy.deepcopy(document)
    for operation in operations:
        if operation['path']=='':
            result=copy.deepcopy(operation['value']);continue
        keys=[key.replace('~1','/').replace('~0','~') for key in operation['path'][1:].split('/')]
        parent=result
        for key in keys[:-1]:parent=parent[int(key)] if isinstance(parent,list) else parent[key]
        key=int(keys[-1]) if isinstance(parent,list) else keys[-1]
        if operation['op']=='remove':del parent[key]
        else:parent[key]=copy.deepcopy(operation['value'])
    return result


def test_public_state_delta_is_lossless_including_permissions_and_version_changes():
    before={'permissions':['sim_stop'],'state_version':7,'evidence':{'a/~':{'rev':'v1','text':'原文保留'}},'nodes':[{'id':'p','status':'ready'}],'old_question':'approve'}
    after={'permissions':[],'state_version':8,'evidence':{'a/~':{'rev':'v2','text':'原文保留'}},'nodes':[{'id':'p','status':'stale'}],'new_question':'重新审批'}
    original=copy.deepcopy(before);patch=state_patch(before,after)
    assert apply_patch(before,patch)==after and before==original
    assert '/evidence/a~1~0/rev' in [entry['path'] for entry in patch]


def test_added_state_values_are_detached_from_the_live_snapshot():
    after={'proposal':{'hash':'actual-hash','arguments':{'temperature':8.}}};patch=state_patch({},after)
    after['proposal']['arguments']['temperature']=99.
    assert apply_patch({},patch)['proposal']['arguments']['temperature']==8.


def test_real_qwen_prefix_extension_rejects_independent_context_concatenation():
    transformers=pytest.importorskip('transformers')
    tokenizer=transformers.AutoTokenizer.from_pretrained('/opt/industrial-models/Qwen3-1.7B',local_files_only=True)
    initial=[{'role':'system','content':'Return coordinator JSON.'},{'role':'user','content':'{"state_version":7}'}]
    prompt=tokenizer.apply_chat_template(initial,tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
    action='{"action":"delegate_monitoring"}'
    action_ids=tokenizer.encode(action+'<|im_end|>',add_special_tokens=False)
    prefix=prompt+action_ids
    continued=initial+[{'role':'assistant','content':action},{'role':'user','content':'{"state_patch":[{"op":"replace","path":"/state_version","value":8}]}'}]
    # The real Qwen template rewrites historical reasoning prefixes when a new
    # user message arrives. Even a semantically equivalent history is NOT the
    # sampled token prefix. The native framework must append observation token
    # fragments with mask=0 rather than retokenize/rewrite sampled history.
    with pytest.raises(ValueError,match='sampled prefix changed'):
        aligned_extension(tokenizer,continued,prefix)
    split=len(prompt)//2
    extension=aligned_extension(tokenizer,initial,prompt[:split])
    assert prompt[:split]+extension==prompt
    independent=[initial[0],{'role':'user','content':'{"state_version":8}'}]
    with pytest.raises(ValueError,match='independent contexts'):aligned_extension(tokenizer,independent,prefix)
