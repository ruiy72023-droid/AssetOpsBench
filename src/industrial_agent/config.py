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
    if (data['generation'].get('expert_context_policy')!='expert_context_v1_20261108'
            or type(data['generation'].get('retrieval_inline_max_bytes')) is not int
            or not 0<=data['generation']['retrieval_inline_max_bytes']<=4096):
        raise ValueError('explicit verified expert context policy and bounded inline source size required')
    return data,{"path":str(path),"sha256":hashlib.sha256(raw).hexdigest()}
