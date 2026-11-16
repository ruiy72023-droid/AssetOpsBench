"""Immutable, checksummed exports for the current ephemeral service generation.

This is a quiescent export, not a cross-database transaction or automatic
Pod-loss recovery service. Existing databases are never dropped or reinitialized.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from industrial_agent.audit import save,stamp
from industrial_agent.native import service_config


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",required=True)
    p.add_argument("--quiescent",action="store_true")
    args=p.parse_args()
    if not args.quiescent:raise SystemExit("stop project writers before exporting; --quiescent required")
    out=Path(args.output);out.mkdir(parents=True,exist_ok=False)
    config=service_config()
    manifest={"at":stamp(),"scope":"quiescent_project_export","couchdb_version":None,"databases":[],
        "cross_database_atomic_snapshot":False,"pod_loss_durability_verified":False}
    with httpx.Client(auth=(config["username"],config["password"]),trust_env=False,timeout=300) as c:
        manifest["couchdb_version"]=c.get(config["url"]+"/").json()["version"]
        r=c.get(config["url"]+"/_all_dbs");r.raise_for_status()
        for db in r.json():
            if not db.startswith("industrial_"):continue
            r=c.get(config["url"]+"/"+db+"/_all_docs",params={"include_docs":"true"});r.raise_for_status()
            docs=[row["doc"] for row in r.json()["rows"]]
            path=out/(db+".json")
            save(path,{"database":db,"docs":docs})
            manifest["databases"].append({"name":db,"file":path.name,"documents":len(docs),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
    save(out/"manifest.json",manifest)
    print(json.dumps({"exported_databases":len(manifest["databases"]),"path":str(out),"pod_loss_durability_verified":False}))


if __name__=="__main__":main()
