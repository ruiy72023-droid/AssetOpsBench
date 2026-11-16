"""Lossless public-state deltas and strict sampled-prefix alignment for verl.

An independent context cannot be concatenated as though it had been sampled
from the prior context. This helper rejects that mismatch rather than hiding it.
"""
import copy


def state_patch(before,after,path=''):
    escape=lambda key:str(key).replace('~','~0').replace('/','~1')
    if isinstance(before,dict) and isinstance(after,dict):
        changes=[{'op':'remove','path':path+'/'+escape(k)} for k in sorted(before.keys()-after.keys())]
        for key in sorted(after):
            subpath=path+'/'+escape(key)
            if key not in before:changes.append({'op':'add','path':subpath,'value':copy.deepcopy(after[key])})
            else:changes+=state_patch(before[key],after[key],subpath)
        return changes
    if isinstance(before,list) and isinstance(after,list) and len(before)==len(after):
        return [change for i,(old,new) in enumerate(zip(before,after)) for change in state_patch(old,new,path+'/'+str(i))]
    return [] if before==after else [{'op':'replace','path':path,'value':copy.deepcopy(after)}]


def aligned_extension(tokenizer,messages,sampled_prefix):
    rebuilt=tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
    if rebuilt[:len(sampled_prefix)]!=sampled_prefix:
        raise ValueError('framework sampled prefix changed; independent contexts must not be concatenated')
    return rebuilt[len(sampled_prefix):]
