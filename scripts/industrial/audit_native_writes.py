"""Measure original upstream write behavior against real, isolated CouchDB."""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from industrial_agent.audit import ROOT,save
from industrial_agent.gateway.workorders import CouchWorkorders
from industrial_agent.native import service_config
from servers.wo.couch import CouchClient
from servers.wo import workorders as wo


async def main():
    run_id="native_behavior_20261103"
    adapter=CouchWorkorders(run_id)
    c=service_config()
    db=CouchClient(c["url"],adapter.db_name,username=c["username"],password=c["password"])
    wonum="NATIVE_BEHAVIOR"
    target="wo:MAIN:"+wonum
    if await db.get(target):raise SystemExit("behavior run already exists; inspect saved evidence, do not replay destructive audit")
    design=json.loads((ROOT/"src/couchdb/_design_workorders.json").read_text())
    adapter.client.put("_design/workorders",json=design).raise_for_status()
    rows=[]
    async def record(name,call):
        result=await call
        document=await db.get(target)
        rows.append({"action":name,"result":result,"document":document})
    await record("create",wo.create_workorder(db,description="Native behavior audit",asset_num="SIM_CHILLER_01",site_id="MAIN",wonum=wonum))
    await record("close_without_approval_or_feedback",wo.close_workorder(db,wonum,"MAIN"))
    await record("approve_after_close",wo.approve_workorder(db,wonum,"MAIN"))
    await record("cancel",wo.cancel_workorder(db,wonum,"MAIN"))
    await record("assign_after_cancel_1",wo.assign_technician(db,wonum,"MAIN","SIM_TECH"))
    await record("assign_after_cancel_2",wo.assign_technician(db,wonum,"MAIN","SIM_TECH"))
    checks={"close_wappr_went_to_comp":rows[1]["document"]["status"]=="COMP",
        "approve_comp_went_to_appr":rows[2]["document"]["status"]=="APPR",
        "cancel_went_to_can":rows[3]["document"]["status"]=="CAN",
        "duplicate_assign_rows":len(rows[-1]["document"]["wplabor"])}
    save(ROOT/"artifacts/industrial/p00_20261103/native_write_behavior.json",{"run_id":run_id,"checks":checks,"trace":rows})
    await db.aclose();adapter.close()
    print(json.dumps(checks))


if __name__=="__main__":asyncio.run(main())
