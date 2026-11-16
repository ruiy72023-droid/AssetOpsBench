"""Reproduce the project-only CouchDB deployment without Docker/system install."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
import urllib.request

import httpx


COUCH_URL="https://apache.jfrog.io/artifactory/couchdb-deb/pool/C/CouchDB/couchdb_3.5.0~focal_amd64.deb"
COUCH_SHA="7ab1f4d34ff425814191f7c945dfc46734ae6f8f9ad146eedd8b317564142a3f"


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--ephemeral",action="store_true",help="Explicitly acknowledge container-local data; no Pod-loss durability claim")
    args=p.parse_args()
    if not args.ephemeral:raise SystemExit("persistent storage has not been configured; --ephemeral is required")
    base=Path("/opt/industrial-services");base.mkdir(exist_ok=True)
    config=base/"service.json"
    if config.exists():
        c=json.loads(config.read_text())
        try:
            r=httpx.get(c["url"]+"/",auth=(c["username"],c["password"]),trust_env=False,timeout=5)
            r.raise_for_status()
            print(json.dumps({"status":"reused","version":r.json()["version"],"url":c["url"],"durability":"container_local_ephemeral"}));return
        except httpx.TransportError:pass
    else:
        c={"url":"http://127.0.0.1:15984","username":"industrial_admin","password":secrets.token_urlsafe(32),"durability":"container_local_ephemeral"}
        config.write_text(json.dumps(c));config.chmod(0o600)
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1",15984))==0:raise SystemExit("port occupied by unverified service; refusing replacement")
    downloads=base/"downloads";downloads.mkdir(exist_ok=True)
    package=downloads/"couchdb_3.5.0_focal.deb"
    if not package.exists():urllib.request.urlretrieve(COUCH_URL,package)
    if hashlib.sha256(package.read_bytes()).hexdigest()!=COUCH_SHA:raise SystemExit("CouchDB package checksum mismatch; preserved for diagnosis")
    moz=downloads/"libmozjs-68-0_68.6.0-1ubuntu1_amd64.deb"
    if not moz.exists():subprocess.run(["apt-get","download","libmozjs-68-0=68.6.0-1ubuntu1"],cwd=downloads,check=True)
    root=base/"rootfs";root.mkdir(exist_ok=True)
    for deb in [package,moz]:subprocess.run(["dpkg-deb","-x",str(deb),str(root)],check=True)
    lib=root/"usr/lib/x86_64-linux-gnu/libmozjs-68.so.0"
    if not lib.exists():lib.symlink_to("libmozjs-68.so.68.6.0")
    (base/"data").mkdir(exist_ok=True)
    ini=base/"industrial.ini"
    if not ini.exists():
        ini.write_text("[couchdb]\nsingle_node=true\ndatabase_dir=/opt/industrial-services/data\nview_index_dir=/opt/industrial-services/data\n\n[chttpd]\nbind_address=127.0.0.1\nport=15984\n\n[httpd]\nbind_address=127.0.0.1\nport=15986\n\n[admins]\n"+c["username"]+"="+c["password"]+"\n\n[log]\nwriter=file\nfile=/opt/industrial-services/couchdb.log\n");ini.chmod(0o600)
    vm=base/"vm.args"
    if not vm.exists():
        vm.write_text("-name industrial_couch@127.0.0.1\n-setcookie "+secrets.token_hex(24)+"\n+S 4:4\n+SDcpu 2\n+SDio 2\n-kernel inet_dist_listen_min 15987 inet_dist_listen_max 15987\n");vm.chmod(0o600)
    couch=root/"opt/couchdb"
    env={**os.environ,"LD_LIBRARY_PATH":str(root/"usr/lib/x86_64-linux-gnu"),"COUCHDB_ARGS_FILE":str(vm),"COUCHDB_INI_FILES":str(couch/"etc/default.ini")+" "+str(ini)}
    with (base/"daemon.log").open("a") as log:
        process=subprocess.Popen([str(couch/"bin/couchdb"),"-noshell","-noinput"],env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    (base/"daemon.pid").write_text(str(process.pid))
    with httpx.Client(auth=(c["username"],c["password"]),trust_env=False,timeout=5) as client:
        for _ in range(30):
            if process.poll() is not None:raise SystemExit("CouchDB exited; inspect daemon.log")
            try:
                r=client.get(c["url"]+"/");r.raise_for_status();break
            except httpx.TransportError:time.sleep(1)
        else:raise SystemExit("CouchDB readiness timeout")
        for name in ["_users","_replicator","_global_changes"]:
            r=client.put(c["url"]+"/"+name)
            if r.status_code not in (201,202,412):r.raise_for_status()
    print(json.dumps({"status":"started","pid":process.pid,"url":c["url"],"version":"3.5.0","durability":"container_local_ephemeral"}))


if __name__=="__main__":main()
