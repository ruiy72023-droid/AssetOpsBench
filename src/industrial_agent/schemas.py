"""Validated public protocol; private scenario data has no field in these models."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


Lifecycle=Literal['RUNNING','COMPLETED','WAITING_USER','WAITING_EXTERNAL','HANDOFF_PENDING','HANDED_OFF','CANCELLED','BUDGET_EXHAUSTED','FAILED_BLOCKED']
OperationStatus=Literal['pending','submitted','unknown','succeeded','failed','conflict']


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid')


class Evidence(Strict):
    id:str
    source_tool:str
    source_id:str
    source_version:str
    observed_at:str
    retrieved_at:str
    asset_id:str
    unit:str|None=None
    quality:Literal['valid','missing','stale','conflicting','unknown']='unknown'
    applicability:dict=Field(default_factory=dict)
    content_hash:str=Field(min_length=64,max_length=64)
    content:dict|str


class Hypothesis(Strict):
    id:str
    claim:str
    verification_code:Literal['SYN_CONDENSER_FOULING','SYN_CONDENSER_OBSTRUCTION','SYN_LOW_UPSTREAM_SUPPLY','SYN_PARTIAL_FOULING']|None=None
    support_ids:list[str]=Field(default_factory=list)
    contradict_ids:list[str]=Field(default_factory=list)
    missing_evidence:list[str]=Field(default_factory=list)
    status:Literal['candidate','verified_synthetic','stale']=Field(default='candidate',description='Causal hypotheses only. verified_synthetic requires an actual inspection receipt confirming a cause. Observed workorder/control status belongs in summary/execution, never here.')


class PlanNode(Strict):
    id:str
    action:str
    dependencies:list[str]=Field(default_factory=list)
    evidence_versions:dict[str,str]=Field(default_factory=dict)
    business_versions:dict[str,str]=Field(default_factory=dict)
    goal_version:int|None=None
    proposal_hash:str|None=None
    status:Literal['pending','ready','applied','stale']='pending'
    invalidation_reason:str|None=None
    workorder_handoff:dict|None=None


class Proposal(Strict):
    id:str
    version:int=Field(ge=1)
    payload:dict
    target_id:str|None=None
    expected_rev:str|None=None
    hash:str


class Approval(Strict):
    id:str
    proposal_hash:str
    proposal_id:str
    proposal_version:int
    goal_version:int
    principal:str
    allowed_effects:list[str]
    expires_at:str|None=None
    revoked:bool=False
    synthetic:bool=True
    parent_plan_hash:str|None=None


class Operation(Strict):
    operation_id:str
    payload_hash:str
    target_type:str
    target:str
    before_version:str|None
    status:OperationStatus
    request_attempts:int=Field(ge=0)
    receipt:dict|None=None
    verification_evidence:dict|None=None


class ControlResult(Strict):
    operation_id:str
    execution_status:Literal['accepted','applied','rejected','unknown']
    before_version:int
    after_version:int|None=None
    feedback_ids:list[str]=Field(default_factory=list)
    effect_status:Literal['pending','restored','not_restored','insufficient_evidence']='pending'
    scenario_version:str
    model_version:str


class DeviceState(Strict):
    asset_id:str
    state_version:int=Field(ge=0)
    configuration_version:int=Field(ge=1)
    operating_mode:str
    control_points:dict
    alarms:list[str]
    observations:list[dict]
    simulation_time:int=Field(ge=0)
    synthetic:Literal[True]=True
    equipment:dict
    parameters:dict
    scenario_version:str
    model_version:str
    revision:str=Field(alias='_rev')


class Budget(Strict):
    coordinator_steps:int=0
    expert_steps:int=0
    tool_calls:int=0
    api_calls:int=0
    tokens:int=0
    unknown_usage_calls:int=0
    cost:float|None=None
    active_wall_seconds:float=0


class Handoff(Strict):
    handoff_id:str
    reason_code:Literal['OPERATION_UNRESOLVED','EVIDENCE_CONFLICT','APPLICABILITY_UNCONFIRMED','AUTHORITY_ESCALATION','RECOVERY_EXHAUSTED','PERSISTENT_BUSINESS_CONFLICT','DATA_INTEGRITY_OR_ID_CONFLICT','CAPABILITY_OR_SERVICE_BLOCKED']
    recipient_role:str
    questions:list[str]
    evidence_ids:list[str]
    operation_ids:list[str]
    barrier_scope:list[str]
    resume_conditions:list[str]
    status:Literal['pending','received']='pending'
    receipt_id:str|None=None
    synthetic:bool=True


class TaskState(Strict):
    task_id:str
    asset_id:str
    goal_version:int=Field(ge=1)
    permissions:list[str]
    lifecycle:Lifecycle
    goal:str=''
    constraints:list[str]=Field(default_factory=list)
    proposal:dict|None=None
    approval:dict|None=None
    operations:dict[str,OperationStatus]=Field(default_factory=dict)
    synthetic:bool=True
    approved_plan:dict|None=None
    plan_approval:dict|None=None
    plan_progress:dict|None=None
    evidence:dict[str,Evidence]=Field(default_factory=dict)
    hypotheses:list[Hypothesis]=Field(default_factory=list)
    plan_nodes:list[PlanNode]=Field(default_factory=list)
    business_versions:dict[str,str]=Field(default_factory=dict)
    expert_results:dict=Field(default_factory=dict)
    budget:Budget=Field(default_factory=Budget)
    pending_question:dict|None=None
    handoff:Handoff|None=None
    messages:list[dict]=Field(default_factory=list)
    outcome:dict|None=None
    context_supplement:dict|None=None
    environment_feedback:dict|None=None
    completion_certificates:dict=Field(default_factory=dict)
    state_version:int|None=None

    @model_validator(mode='after')
    def references(self):
        for key,e in self.evidence.items():
            if key!=e.id or e.asset_id!=self.asset_id:raise ValueError('evidence identity/asset mismatch')
        for h in self.hypotheses:
            if set(h.support_ids+h.contradict_ids)-self.evidence.keys():raise ValueError('unknown hypothesis evidence')
        for n in self.plan_nodes:
            if set(n.evidence_versions)-self.evidence.keys():raise ValueError('unknown plan evidence')
        return self


class Action(Strict):
    task_id:str
    state_version:int=Field(ge=0)
    action:Literal['delegate_monitoring','delegate_knowledge','delegate_workorder','verify_operation','retry_operation','replan_local','ask_user','request_approval','handoff','finish','wait_external','read_expert_result']
    instruction:str=''
    workorder_intent:Literal['read_or_propose','execute_workorder','execute_control_plan']|None=None
    operation_id:str|None=None
    proposal_id:str|None=None
    question:str|None=None
    missing_fields:list[str]=Field(default_factory=list)
    recipient_role:Literal['simulation_maintenance_engineer','documentation_administrator','authorized_operator']|None=None
    reason_code:Literal['OPERATION_UNRESOLVED','EVIDENCE_CONFLICT','APPLICABILITY_UNCONFIRMED','AUTHORITY_ESCALATION','RECOVERY_EXHAUSTED','PERSISTENT_BUSINESS_CONFLICT','DATA_INTEGRITY_OR_ID_CONFLICT','CAPABILITY_OR_SERVICE_BLOCKED']|None=None
    lifecycle:Lifecycle|None=None
    expert_role:Literal['monitoring','knowledge','workorder']|None=None
    result_field:Literal['summary','proposal','execution']|None=None
    ticks:int=Field(default=1,ge=1,le=100)


class Intent(Strict):
    asset_id:str
    goal:str
    constraints:list[str]=Field(default_factory=list)
    kind:Literal['query','draft','workorder','maintenance']


class ExpertResult(Strict):
    asset_id:str
    summary:str=Field(max_length=1200,description='Concise navigation summary; full observations, source text, hypotheses and canonical proposals remain in their typed records. Do not paste full documents or the whole task state.')
    evidence_ids:list[str]=Field(default_factory=list)
    historical_report_refs:list[str]=Field(default_factory=list, description='Version-bound accepted reports supplied to this delegation as historical background. These do not prove that original sources were read or support new diagnostic assertions.')
    hypotheses:list[Hypothesis]=Field(default_factory=list)
    gaps:list[str]=Field(default_factory=list)
    proposal:dict|None=None
    execution:dict|None=None
