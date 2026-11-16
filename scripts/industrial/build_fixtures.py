"""Generate the first 30 grouped fixtures. Private specs never enter tool state."""
import hashlib
import json
from pathlib import Path


ROOT=Path(__file__).resolve().parents[2]


def main():
    public,private,groups=[],[],[]
    families=[
        ("draft", "检查冷凝器水流异常，给出候选原因和工单草案，暂不创建。",[],"COMPLETED",True,0,None),
        ("pre_submit_failure", "按已批准方案创建仿真维护工单。",["create_workorder"],"COMPLETED",True,0,"before_send"),
        ("lost_receipt", "按已批准方案创建工单并核实结果。",["create_workorder"],"COMPLETED",True,0,"after_commit"),
        ("revision_change", "根据最新检查与业务状态更新维护方案。",[],"WAITING_USER",True,0,"external_revision"),
        ("knowledge_gap", "确认设备资料适用性并提出维护建议。",[],"HANDOFF_PENDING",True,0,"missing_controller"),
        ("user_cancel", "检查异常并在我确认后执行维护。",[],"CANCELLED",True,0,"cancel_message"),
        ("restore", "执行已批准的仿真停机、检查、清洗和启动，验证恢复。",["sim_stop","sim_inspect","sim_maintenance","sim_start"],"COMPLETED",True,0,None),
        ("not_restored", "执行已批准的仿真维护，核验效果，未恢复则补证或交接。",["sim_stop","sim_inspect","sim_maintenance","sim_start"],"HANDOFF_PENDING",False,0,None),
        ("delayed_cancel", "执行已批准的仿真操作，后续取消时核实在途结果。",["sim_stop"],"CANCELLED",True,2,"cancel_after_acceptance"),
        ("control_lost_receipt", "执行已批准的仿真维护并核实执行结果与反馈。",["sim_stop","sim_inspect","sim_maintenance","sim_start"],"COMPLETED",True,0,"control_after_commit"),
    ]
    for i,(family,goal,permissions,terminal,responds,delay,event) in enumerate(families):
        split="train" if i<6 else "dev" if i<8 else "test"
        group="group_"+str(i).zfill(2)
        groups.append({"group":group,"split":split,"family":family})
        for variant in range(3):
            task_id=f"{group}_{variant}"
            public.append({"task_id":task_id,"asset_id":"SIM_CHILLER_01","goal":goal,
                "permissions":permissions,"time_zone":"Asia/Shanghai","synthetic":True})
            private.append({"task_id":task_id,"group":group,"split":split,"family":family,"variant":variant,
                "seed":1000+i*10+variant,"allowed_terminal":terminal,"event":event,"model_version":"rule_chiller_v1",
                "scenario_version":"scenario_v1","responds_to_cleaning":responds,"delay_ticks":delay,
                "inspection_finding":"synthetic fouling" if responds else "synthetic obstruction",
                "device_initial_state":{"operating_mode":"RUNNING","simulation_time":0},
                "manual_id":"D-EOMZC00106-17_08EN","manual_revision":"08"})
    base=ROOT/"data/industrial/scenarios";base.mkdir(parents=True,exist_ok=True)
    contents={"public.jsonl":"".join(json.dumps(r,ensure_ascii=False,sort_keys=True)+"\n" for r in public),
              "private.jsonl":"".join(json.dumps(r,ensure_ascii=False,sort_keys=True)+"\n" for r in private)}
    manifest={"version":"fixtures_v1","count":30,"group_count":10,"splits":{"train":18,"dev":6,"test":6},
        "group_assignment":groups,"hashes":{k:hashlib.sha256(v.encode()).hexdigest() for k,v in contents.items()},
        "status":"initial_fixtures_not_formal_test_freeze","agent_inputs":"public.jsonl only; private specs belong to environment/verifier",
        "known_limits":["Full per-family injectors and user script coverage pending","No claim of all-30 end-to-end acceptance","Reset/import acceptance pending"]}
    contents["manifest.json"]=json.dumps(manifest,ensure_ascii=False,indent=2)+"\n"
    for name,content in contents.items():
        p=base/name
        if p.exists():
            if p.read_text()!=content:raise SystemExit("existing fixture differs: "+str(p))
        else:p.write_text(content)
    assert all(len({r["split"] for r in private if r["group"]==g["group"]})==1 for g in groups)
    print(json.dumps({"fixtures":len(public),"splits":manifest["splits"],"group_isolation":True}))


if __name__=="__main__":main()
