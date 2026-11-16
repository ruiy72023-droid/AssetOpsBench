"""Private fixture schema and explicit semantic-event materialization."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Scenario(BaseModel):
    model_config=ConfigDict(extra='forbid')
    task_id:str
    group:str
    split:Literal['train','dev','test']
    family:Literal['draft','pre_submit_failure','lost_receipt','revision_change','knowledge_gap','user_cancel','restore','not_restored','delayed_cancel','control_lost_receipt']
    variant:int=Field(ge=0)
    seed:int
    allowed_terminal:str
    event:Literal['before_send','after_commit','external_revision','missing_controller','cancel_message','cancel_after_acceptance','control_after_commit']|None
    model_version:Literal['rule_chiller_v1']
    scenario_version:Literal['scenario_v1']
    responds_to_cleaning:bool
    delay_ticks:int=Field(ge=0)
    inspection_finding:str
    device_initial_state:dict
    manual_id:Literal['D-EOMZC00106-17_08EN']
    manual_revision:Literal['08']

    def environment_spec(self):
        if self.device_initial_state!={'operating_mode':'RUNNING','simulation_time':0}:
            raise ValueError('fixture initial state is not implemented by this simulator version')
        spec=self.model_dump()
        if self.event=='missing_controller':spec['equipment_override']={'controller':None}
        elif self.event in {'cancel_message','cancel_after_acceptance'}:
            spec['events']=[{'id':self.task_id+'_cancel','kind':'user_cancel',
                'trigger':'sim_read_state_returned' if self.event=='cancel_message' else 'execute_control_plan_returned'}]
        elif self.event=='external_revision':
            spec['events']=[{'id':self.task_id+'_revision','kind':'external_device_change',
                'trigger':'propose_control_plan_returned','changes':{'parameters':{'temperature_setpoint':8.0}}}]
        return spec
