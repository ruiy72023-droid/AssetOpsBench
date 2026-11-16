"""Restore immutable project exports into absent DBs; preserve existing live DBs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from industrial_agent.native import service_config


def restore_database(client,url,name,docs,snapshot_hash):
    if not re.fullmatch(r"industrial_[a-z0-9_]+",name):raise ValueError("non-project database refused")
    endpoint=url.rstrip("/")+"/"+name
    r=client.get(endpoint)
    if r.status_code==200:
        marker=client.get(endpoint+"/_local/industrial_restore")
        if marker.status_code==404:return {"database":name,"status":"existing_untouched"}
        marker.raise_for_status();progress=marker.json()
        if progress["snapshot_hash"]!=snapshot_hash:raise ValueError("restore snapshot differs from earlier import")
        if progress.get("complete"):return {"database":name,"status":"already_restored"}
    elif r.status_code==404:
        client.put(endpoint).raise_for_status()
        progress={"_id":"_local/industrial_restore","snapshot_hash":snapshot_hash,"complete":False}
        client.put(endpoint+"/_local/industrial_restore",json=progress).raise_for_status()
        progress=client.get(endpoint+"/_local/industrial_restore").json()
    else:r.raise_for_status()
    for i in range(0,len(docs),500):
        r=client.post(endpoint+"/_bulk_docs",json={"new_edits":False,"docs":docs[i:i+500]});r.raise_for_status()
        if any(x.get("error") for x in r.json()):raise RuntimeError("restore bulk document error")
    r=client.get(endpoint+"/_all_docs",params={"include_docs":"true"});r.raise_for_status()
    restored={x["id"]:x["doc"] for x in r.json()["rows"]}
    if restored!={d["_id"]:d for d in docs}:raise ValueError("restored documents differ from source snapshot")
    progress["complete"]=True
    client.put(endpoint+"/_local/industrial_restore",json=progress).raise_for_status()
    return {"database":name,"status":"restored_and_verified","documents":len(docs)}


def main():
    p=argparse.ArgumentParser();p.add_argument("--snapshot",required=True);args=p.parse_args()
    folder=Path(args.snapshot).resolve();manifest=json.loads((folder/"manifest.json").read_text())
    c=service_config();rows=[]
    with httpx.Client(auth=(c["username"],c["password"]),trust_env=False,timeout=300) as client:
        for row in manifest["databases"]:
            if row["file"]!=row["name"]+".json":raise ValueError("invalid snapshot filename")
            f=folder/row["file"]
            if hashlib.sha256(f.read_bytes()).hexdigest()!=row["sha256"]:raise ValueError("snapshot checksum mismatch")
            data=json.loads(f.read_text())
            if data["database"]!=row["name"]:raise ValueError("snapshot identity mismatch")
            rows.append(restore_database(client,c["url"],row["name"],data["docs"],row["sha256"]))
    print(json.dumps(rows))


if __name__=="__main__":main()
