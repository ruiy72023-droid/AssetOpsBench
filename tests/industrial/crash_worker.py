import os
import sys

from industrial_agent.gateway.dispatcher import Gateway
from industrial_agent.gateway.workorders import CouchWorkorders
from industrial_agent.state.store import Store

path, run_id, point = sys.argv[1:]
store = Store(path, ephemeral=True)
adapter = CouchWorkorders(run_id)


def fault(stage):
    if point == stage:
        os._exit(77)


gateway = Gateway(store, adapter, fault=fault)
operation = gateway.prepare("task", "create")
gateway.submit(operation["operation_id"])
raise RuntimeError("crash point was not reached")
