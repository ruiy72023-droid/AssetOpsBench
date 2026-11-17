"""Explicit train-only development arms; no automatic route choice or action repair."""
import json

def confirmation_allowed(results):
    control=[r for r in results if r['local_development_arm']=='current']
    candidate=[r for r in results if r['local_development_arm']!='current']
    return len(control)==len(candidate)==3 and sum(r['success'] for r in candidate)>sum(r['success'] for r in control)

def configure(plan,case,provider):
    if plan['split']!='train' or plan['model_kind']!='local_development':
        raise ValueError('candidate arms restricted to registered training development')
    arm=case['local_development_arm']
    if arm not in ('current','thinking','example'):
        raise ValueError('unknown development arm')
    provider.generation_options={'enable_thinking':arm=='thinking'}

def add_example(runtime,example):
    original=runtime.coordinator_messages
    def messages(*args,**kwargs):
        result=original(*args,**kwargs)
        result[0]['content']+='\n以下为另一训练episode的完整决策序列，仅示范流程衔接。所有ID、参数与指令均属于示例，必须依据当前真实状态重新选择，不能复制。示例省略环境回执，不是当前事实：'+json.dumps(example['actions'],ensure_ascii=False)
        return result
    runtime.coordinator_messages=messages
