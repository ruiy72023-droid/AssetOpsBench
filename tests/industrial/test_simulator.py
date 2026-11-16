from __future__ import annotations

import copy
import json
import uuid

import httpx
import pytest

from industrial_agent.environment.simulator import CouchSimulator, verify_recovery
from industrial_agent.gateway.dispatcher import Gateway, approve, proposal
from industrial_agent.state.store import Conflict, Store


def setup(tmp_path, *, responds=True, delay=0, reject=None):
    private=tmp_path/"private_scenario.json"
    private.write_text(json.dumps({"scenario_version":"scenario_v1","model_version":"rule_chiller_v1",
        "responds_to_cleaning":responds,"inspection_finding":"synthetic fouling" if responds else "synthetic obstruction",
        "delay_ticks":delay,"reject_action":reject}))
    run_id="sim_"+uuid.uuid4().hex[:16]
    adapter=CouchSimulator(run_id,private)
    initial=adapter.initialize()
    store=Store(tmp_path/"task.sqlite",ephemeral=True)
    store.create_task("task","SIM_CHILLER_01",list(adapter.supported_actions))
    g=Gateway(store,adapter)
    return store,adapter,g,initial,run_id,private


def command(store,sim,g,action,args=None):
    current=sim.public_state("SIM_CHILLER_01")
    p=proposal("SIM_CHILLER_01",action,args or {},target_id="SIM_CHILLER_01",expected_rev=current["_rev"])
    state=store.load_task("task")
    store.update_task("task",state["state_version"],event_id=uuid.uuid4().hex,proposal=p,approval=approve(p))
    op=g.prepare("task",action)
    return op,g.submit(op["operation_id"])


@pytest.mark.parametrize("responds,expected",[(True,True),(False,False)])
def test_stop_inspect_maintain_start_and_feedback(tmp_path,responds,expected):
    store,sim,g,initial,_,_=setup(tmp_path,responds=responds)
    try:
        assert not verify_recovery(initial)
        for action,args in [("sim_stop",{}),("sim_inspect",{"inspection":"condenser"}),
                            ("sim_maintenance",{"procedure":"clean_condenser"}),("sim_start",{})]:
            op,result=command(store,sim,g,action,args)
            assert result["status"]=="succeeded"
            if action=="sim_stop":assert sim.public_state("SIM_CHILLER_01")["operating_mode"]=="STOPPED"
            assert sim.get_operation("SIM_CHILLER_01",op["operation_id"])["effect_status"]=="pending"
        assert not verify_recovery(sim.public_state("SIM_CHILLER_01"))
        for i in range(1,4):sim.advance("SIM_CHILLER_01",ticks=1,event_id=f"observation_{i}")
        state=sim.public_state("SIM_CHILLER_01")
        assert verify_recovery(state) is expected
        assert len(sim.read("SIM_CHILLER_01")["industrial_operations"])==4
        assert store.replay("task")==store.load_task("task")
    finally:g.close();sim.close();store.close()


def test_delay_read_does_not_advance_and_cancel_preserves_inflight(tmp_path):
    store,sim,g,_,run_id,private=setup(tmp_path,delay=2)
    try:
        op,result=command(store,sim,g,"sim_stop")
        assert result["status"]=="submitted"
        before=sim.public_state("SIM_CHILLER_01")
        for _ in range(3):assert sim.public_state("SIM_CHILLER_01")==before
        assert g.barrier("SIM_CHILLER_01")==[op["operation_id"]]
        state=store.load_task("task")
        store.update_task("task",state["state_version"],event_id="cancel",lifecycle="CANCELLED")
        sim.close();sim=CouchSimulator(run_id,private)
        sim.advance("SIM_CHILLER_01",ticks=2,event_id="advance_after_cancel")
        assert sim.public_state("SIM_CHILLER_01")["operating_mode"]=="STOPPED"
        g.adapter=sim
        assert g.verify(op["operation_id"])["status"]=="succeeded"
        assert store.load_task("task")["lifecycle"]=="CANCELLED"
    finally:g.close();sim.close();store.close()


def test_control_lost_response_does_not_repeat_maintenance(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        command(store,sim,g,"sim_stop")
        apply=sim.apply
        def lost(op,current):
            apply(op,current)
            raise httpx.ReadTimeout("synthetic response loss")
        sim.apply=lost
        op,result=command(store,sim,g,"sim_maintenance",{"procedure":"clean_condenser"})
        assert result["status"]=="unknown"
        sim.apply=apply
        assert g.verify(op["operation_id"])["status"]=="succeeded"
        g.submit(op["operation_id"])
        records=sim.read("SIM_CHILLER_01")["industrial_operations"].values()
        assert sum(r["action"]=="sim_maintenance" for r in records)==1
    finally:g.close();sim.close();store.close()


def test_rejection_is_not_effect_success(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        op,result=command(store,sim,g,"sim_maintenance",{"procedure":"clean_condenser"})
        assert result["status"]=="failed"
        assert sim.get_operation("SIM_CHILLER_01",op["operation_id"])["reason"]=="requires_stopped_device"
        assert not verify_recovery(sim.public_state("SIM_CHILLER_01"))
    finally:g.close();sim.close();store.close()


def test_public_view_has_no_hidden_scenario_or_future_events(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path,delay=2)
    try:
        command(store,sim,g,"sim_stop")
        public=sim.public_state("SIM_CHILLER_01")
        assert not ({"responds_to_cleaning","inspection_finding","pending_events","industrial_operations","applied_event_ids"}&public.keys())
        assert "synthetic fouling" not in json.dumps(public)
        assert public["synthetic"] is True
        assert public["simulation_time"]==0
    finally:g.close();sim.close();store.close()


def test_scheduler_event_id_replay_is_idempotent(tmp_path):
    store,sim,g,_,_,_=setup(tmp_path)
    try:
        a=sim.advance("SIM_CHILLER_01",ticks=1,event_id="tick_1")
        b=sim.advance("SIM_CHILLER_01",ticks=1,event_id="tick_1")
        assert a==b
    finally:g.close();sim.close();store.close()


@pytest.mark.parametrize("value",[0,16,float("nan"),True])
def test_invalid_control_parameter_refused(value):
    with pytest.raises(ValueError):proposal("SIM_CHILLER_01","sim_set_parameter",{"point":"temperature_setpoint","value":value},target_id="SIM_CHILLER_01",expected_rev="1-a")
