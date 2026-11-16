import copy

import pytest

from industrial_agent.environment.approved_plan import build_plan,grant_plan,run_approved_plan
from industrial_agent.environment.simulator import verify_recovery
from .test_simulator import setup


def plan_for(sim):
    return build_plan("SIM_CHILLER_01",sim.public_state("SIM_CHILLER_01")["_rev"],[
        {"action":"sim_stop","arguments":{}},
        {"action":"sim_inspect","arguments":{"inspection":"condenser"}},
        {"action":"sim_maintenance","arguments":{"procedure":"clean_condenser"}},
        {"action":"sim_start","arguments":{}}])


def test_one_parent_approval_runs_continuously_and_keeps_effect_separate(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        grant_plan(store,"task",plan_for(sim),principal="synthetic_user")
        grant=store.load_task("task")["plan_approval"]
        result=run_approved_plan(store,g,"task")
        assert result["execution"]=="applied" and len(result["operations"])==4
        assert store.load_task("task")["plan_approval"]==grant
        assert result["effect"]=="requires_feedback_verification"
        assert not verify_recovery(sim.public_state("SIM_CHILLER_01"))
        for i in range(3):sim.advance("SIM_CHILLER_01",ticks=1,event_id=f"plan_feedback_{i}")
        assert verify_recovery(sim.public_state("SIM_CHILLER_01"))
        assert run_approved_plan(store,g,"task")["operations"]==result["operations"]
        assert len(sim.read("SIM_CHILLER_01")["industrial_operations"])==4
    finally:g.close();sim.close();store.close()


def test_revoked_parent_approval_prevents_next_action(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        grant_plan(store,"task",plan_for(sim),principal="synthetic_user")
        state=store.load_task("task");grant=copy.deepcopy(state["plan_approval"]);grant["revoked"]=True
        store.update_task("task",state["state_version"],event_id="revoke",plan_approval=grant)
        with pytest.raises(PermissionError):run_approved_plan(store,g,"task")
        assert not sim.read("SIM_CHILLER_01")["industrial_operations"]
    finally:g.close();sim.close();store.close()


def test_external_device_change_invalidates_first_plan_step(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        grant_plan(store,"task",plan_for(sim),principal="synthetic_user")
        sim.advance("SIM_CHILLER_01",ticks=1,event_id="external_version_change")
        result=run_approved_plan(store,g,"task")
        assert result["execution"]=="conflict"
        assert sim.public_state("SIM_CHILLER_01")["operating_mode"]=="RUNNING"
    finally:g.close();sim.close();store.close()


def test_interrupted_approved_plan_resumes_without_repeating_control(tmp_path):
    class ProcessInterrupted(BaseException):pass
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        grant_plan(store,"task",plan_for(sim),principal="synthetic_user")
        def crash(point):
            if point=="after_business_commit":raise ProcessInterrupted()
        g.fault=crash
        with pytest.raises(ProcessInterrupted):run_approved_plan(store,g,"task")
        assert sim.public_state("SIM_CHILLER_01")["operating_mode"]=="STOPPED"
        g.fault=None
        result=run_approved_plan(store,g,"task")
        assert result["execution"]=="applied" and len(result["operations"])==4
        assert len(sim.read("SIM_CHILLER_01")["industrial_operations"])==4
    finally:g.close();sim.close();store.close()
