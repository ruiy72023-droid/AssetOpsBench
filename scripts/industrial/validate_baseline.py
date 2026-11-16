"""Independent checks of native baseline tool outputs against raw CouchDB docs."""
import hashlib
import json
from pathlib import Path
import sys

import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from industrial_agent.audit import ROOT,save
from industrial_agent.native import service_config


def main():
    folder=ROOT/"artifacts/industrial/native_baseline_20261103_serialization_fixed"
    c=service_config()
    prefix="industrial_baseline_20261103_"
    with httpx.Client(auth=(c["username"],c["password"]),trust_env=False,timeout=300) as client:
        def docs(collection):
            r=client.get(c["url"]+"/"+prefix+collection+"/_all_docs",params={"include_docs":"true"});r.raise_for_status()
            return [row["doc"] for row in r.json()["rows"] if not row["id"].startswith("_design/")]
        assets=docs("asset");iot=docs("iot");catalog=docs("failure_mode")
    checks=[]
    def result(name):
        d=json.loads((folder/(name+".trajectory.json")).read_text())
        assert all(not s["error"] for s in d["trajectory"])
        assert all(s["server"]!="wo" or s["tool"].startswith(("list_","get_")) for s in d["trajectory"])
        return d,json.loads(d["trajectory"][-1]["response"])
    d,r=result("asset_inventory")
    expected=sorted(a["assetnum"] for a in assets if a.get("siteid")=="MAIN")
    checks.append({"task":"asset_inventory","passed":r["assets"]==expected and all(a in d["answer"] for a in expected),"raw_count":len(expected)})
    d,r=result("history")
    expected=sorted([o for o in iot if o.get("asset_id")=="Chiller 6" and "2020-06-01T00:00:00"<=o["timestamp"]<"2020-06-01T01:00:00"],key=lambda o:o["timestamp"])[:5]
    expected=[{k:v for k,v in o.items() if k not in {"_id","_rev","dataset","type","doctype"}} for o in expected]
    checks.append({"task":"history","passed":r["observations"]==expected and len(expected)==4,"raw_count":len(expected),"note":"4 available observations; no fabricated fifth"})
    d,r=result("failure_catalog")
    expected=next(o for o in catalog if o.get("asset_class")=="pump")
    checks.append({"task":"failure_catalog","passed":r["failure_modes"]==expected["failure_modes"] and all(m in d["answer"] for m in expected["failure_modes"]),"source":"native synthetic pump sample"})
    save(folder/"independent_validation.json",{"checks":checks,"passed":all(c["passed"] for c in checks),"business_ground_truth":"raw CouchDB records","llm_judge_used":False})
    print(json.dumps(checks))
    assert all(c["passed"] for c in checks)


if __name__=="__main__":main()
