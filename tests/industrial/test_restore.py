import hashlib
import importlib.util
import uuid
from pathlib import Path

import httpx

from industrial_agent.gateway.workorders import CouchWorkorders
from industrial_agent.native import service_config
from industrial_agent.state.store import Store


def test_immutable_sqlite_export_and_real_couchdb_restore(tmp_path):
    store=Store(tmp_path/"state.sqlite",ephemeral=True)
    store.create_task("task","SIM_CHILLER_01",[])
    backup=tmp_path/"backup.sqlite"
    checksum=store.backup(backup)
    assert checksum==hashlib.sha256(backup.read_bytes()).hexdigest()
    restored=Store(backup,ephemeral=True)
    assert restored.load_task("task")==store.load_task("task")
    assert restored.replay("task")==store.replay("task")
    restored.close();store.close()
    source=CouchWorkorders("restore_source_"+uuid.uuid4().hex[:12])
    source.client.put("test_doc",json={"_id":"test_doc","synthetic":True,"state_version":3,"pending_events":[{"event_id":"e1","due":4}]}).raise_for_status()
    doc=source.read("test_doc")
    module_path=Path(__file__).resolve().parents[2]/"scripts/industrial/restore_recovery.py"
    spec=importlib.util.spec_from_file_location("industrial_restore",module_path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    c=service_config();target="industrial_restore_target_"+uuid.uuid4().hex[:12]
    with httpx.Client(auth=(c["username"],c["password"]),trust_env=False,timeout=30) as client:
        a=mod.restore_database(client,c["url"],target,[doc],"synthetic_snapshot_hash")
        b=mod.restore_database(client,c["url"],target,[doc],"synthetic_snapshot_hash")
        assert a["status"]=="restored_and_verified" and b["status"]=="already_restored"
        assert client.get(c["url"]+"/"+target+"/test_doc").json()==doc
        # Existing independent business databases have no import marker, so they
        # are preserved rather than treated as an invitation to reinitialize.
        untouched=mod.restore_database(client,c["url"],source.db_name,[],"other")
        assert untouched["status"]=="existing_untouched"
    source.close()
