"""Versioned transport settings; controlled spending is the current default."""
import hashlib
import os
from pathlib import Path

import yaml


def load_budget():
    root=Path(__file__).resolve().parents[2]
    path=Path(os.getenv("INDUSTRIAL_BUDGET_PROFILE",root/"configs/industrial/controlled_budget_20261105.yaml"))
    raw=path.read_bytes();data=yaml.safe_load(raw)
    if data.get("profile") != "controlled":
        raise ValueError("current user cost policy requires controlled budget; historical generous profiles cannot run")
    for k in ["coordinator_steps","expert_steps_per_delegation","tool_calls","api_calls","input_plus_output_tokens","active_wall_seconds"]:
        v=data["limits"][k]
        if not isinstance(v,int) or isinstance(v,bool) or v<=0:raise ValueError("invalid budget field: "+k)
    for k in ["coordinator_max_new_tokens","expert_max_new_tokens","judge_max_new_tokens","summary_max_new_tokens","intent_max_new_tokens","max_no_progress_visits","max_consecutive_action_rejections"]:
        if type(data["generation"][k]) is not int or data["generation"][k]<=0:raise ValueError("invalid generation budget: "+k)
    system_v3 = data['generation'].get('system_domain_policy', '').startswith(('system_goal_agents_v3_', 'system_goal_agents_v4_'))
    inline_cap = 8192 if system_v3 else 4096
    if (data['generation'].get('expert_context_policy')!='expert_context_v1_20261108'
            or type(data['generation'].get('retrieval_inline_max_bytes')) is not int
            or not 0<=data['generation']['retrieval_inline_max_bytes']<=inline_cap):
        raise ValueError('explicit verified expert context policy and bounded inline source size required')
    if system_v3 and (type(data['generation'].get('feedback_inline_max_bytes')) is not int
                      or not 0 < data['generation']['feedback_inline_max_bytes'] <= 8192):
        raise ValueError('system v3 requires an explicit feedback inline bound at most 8192 bytes')
    if data['generation'].get('system_domain_policy', '').startswith('system_goal_agents_v4_'):
        calls = data['generation'].get('coordinator_calls_per_decision')
        recursion = data['generation'].get('coordinator_graph_recursion_limit')
        if type(calls) is not int or not 1 <= calls <= 2 or type(recursion) is not int or recursion < 16:
            raise ValueError('system v4 requires at most two coordinator calls and enough graph-node headroom')
    return data,{"path":str(path),"sha256":hashlib.sha256(raw).hexdigest()}
