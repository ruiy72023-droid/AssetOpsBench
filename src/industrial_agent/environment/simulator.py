from __future__ import annotations

import copy
import json
from pathlib import Path
from urllib.parse import quote

from industrial_agent.gateway.workorders import CouchWorkorders
from industrial_agent.native import namespace, service_config
from industrial_agent.state.store import Conflict, digest


def public_document(doc):
    allowed={'asset_id','_rev','synthetic','state_version','configuration_version','scenario_version','model_version',
             'equipment','operating_mode','simulation_time','parameters','control_points','alarms','observations'}
    return copy.deepcopy({k:v for k,v in doc.items() if k in allowed})


class CouchSimulator(CouchWorkorders):
    """Persistent rule environment. Hidden scenario settings stay in a private file.

    Only trusted environment code calls apply/advance. Expert-facing readers
    receive public_state/get_operation; those never advance the clock.
    """
    target_type = "device"
    supported_actions = {"sim_start", "sim_stop", "sim_inspect", "sim_maintenance", "sim_set_parameter"}

    def __init__(self, run_id, private_scenario, *, config=None):
        # Reuse the audited real CouchDB client implementation, with a dedicated
        # devices database rather than mixing simulation aggregates with WOs.
        super().__init__(run_id, config=config)
        self.client.close()
        import httpx
        c = config or service_config()
        self.db_name = namespace(run_id) + "devices"
        self.client = httpx.Client(base_url=c["url"].rstrip("/") + "/" + self.db_name + "/",
            auth=(c["username"],c["password"]),timeout=300,trust_env=False,transport=httpx.HTTPTransport(retries=0))
        r = self.client.put("")
        if r.status_code not in (201,202,412):r.raise_for_status()
        self.private_path = Path(private_scenario)
        self.scenario = json.loads(self.private_path.read_text())
        if "recovery_profile" in self.scenario:
            from .recovery_profiles_20261113 import validate
            validate(self.scenario["recovery_profile"])
        if "telemetry_profile" in self.scenario:
            from .telemetry_profiles_20261114 import validate
            validate(self.scenario["telemetry_profile"])
        if self.scenario["model_version"] != "rule_chiller_v1":
            raise ValueError("unsupported simulator version")

    def initialize(self, asset_id="SIM_CHILLER_01"):
        doc = self.read(asset_id)
        if doc:
            return self.public_state(asset_id)
        doc = {"_id":asset_id,"asset_id":asset_id,"synthetic":True,"state_version":0,"configuration_version":1,
            "scenario_version":self.scenario["scenario_version"],"model_version":"rule_chiller_v1",
            "equipment":{"brand":"Daikin","model":"EWWD-VZXS","controller":"MicroTech","manual_revision":"08",
                         "simulation_configuration":True},
            "operating_mode":"RUNNING","simulation_time":0,"parameters":{"temperature_setpoint":7.0},
            "control_points":{"temperature_setpoint":{"unit":"degC","writable":True,"minimum":5,"maximum":15,"synthetic_limits":True}},
            "alarms":["LOW_CONDENSER_FLOW"],"observations":[],"industrial_operations":{},"pending_events":[],"applied_event_ids":[]}
        if 'normal_initial_parameters' in self.scenario:
            from .normal_initial_parameters_20261117 import validate_initial_parameters
            doc['parameters'].update(validate_initial_parameters(self.scenario['normal_initial_parameters']))
        self._observe(doc,"initial")
        doc['equipment'].update(self.scenario.get('equipment_override',{}))
        self.client.put(quote(asset_id,safe=""),json=doc).raise_for_status()
        return self.public_state(asset_id)

    def public_state(self, asset_id):
        doc = self.read(asset_id)
        if doc is None:raise KeyError(asset_id)
        return public_document(doc)

    def get_operation(self, asset_id, operation_id):
        doc = self.read(asset_id)
        return copy.deepcopy((doc or {}).get("industrial_operations",{}).get(operation_id))

    def _observe(self, doc, event_id):
        maintenances = sum(r["action"] == "sim_maintenance" and r["execution_status"] == "applied"
                          for r in doc["industrial_operations"].values())
        repaired = self.scenario["responds_to_cleaning"] and maintenances > 0
        flow = 100.0 if repaired else 20.0
        if "recovery_profile" in self.scenario:
            from .recovery_profiles_20261113 import flow_for
            flow=flow_for(self.scenario["recovery_profile"],doc)
            repaired=80<=flow<=120
        if doc["operating_mode"] == "STOPPED":flow=0.0
        # These numbers are explicit simulation parameters, never manufacturer limits.
        observed = {"id": "feedback_"+digest([doc["asset_id"],event_id])[:24],"timestamp":doc["simulation_time"],
                    "asset_id":doc["asset_id"],"flow":flow,"unit":"synthetic_flow_units","quality":"valid",
                    "operating_mode":doc["operating_mode"],"synthetic":True,"model_version":"rule_chiller_v1"}
        if "telemetry_profile" in self.scenario:
            from .telemetry_profiles_20261114 import observe
            observed=observe(self.scenario["telemetry_profile"],observed)
        if observed["id"] not in {o["id"] for o in doc["observations"]}:doc["observations"].append(observed)
        doc["alarms"] = [] if repaired and doc["operating_mode"] == "RUNNING" else ["LOW_CONDENSER_FLOW"]
        return observed["id"]

    def _execute(self, doc, operation_id):
        rec = doc["industrial_operations"][operation_id]
        action = rec["action"]
        reason = None
        if action in {"sim_inspect","sim_maintenance","sim_set_parameter"} and doc["operating_mode"] != "STOPPED":
            reason="requires_stopped_device"
        if action == "sim_start" and doc["operating_mode"] != "STOPPED":reason="already_running"
        if action == "sim_stop" and doc["operating_mode"] != "RUNNING":reason="already_stopped"
        if self.scenario.get("reject_action") == action:reason="scenario_execution_rejected"
        if reason:
            rec.update(execution_status="rejected",reason=reason)
            return
        if action == "sim_stop":doc["operating_mode"]="STOPPED"
        if action == "sim_start":doc["operating_mode"]="RUNNING"
        if action == "sim_set_parameter":
            doc["parameters"][rec["arguments"]["point"]]=rec["arguments"]["value"]
            doc["configuration_version"]+=1
        rec["execution_status"]="applied"
        if action == "sim_inspect":
            finding=self.scenario['inspection_finding']
            standards={'synthetic fouling':('SYN_CONDENSER_FOULING','仿真内检查证实：冷凝器污垢。'),
                       'synthetic obstruction':('SYN_CONDENSER_OBSTRUCTION','仿真内检查证实：冷凝器阻塞。'),
                       'synthetic low upstream supply':('SYN_LOW_UPSTREAM_SUPPLY','仿真内检查证实：上游供流偏低。'),
                       'synthetic partial fouling':('SYN_PARTIAL_FOULING','仿真内检查证实：可部分清除的污垢。')}
            code,claim=standards.get(finding,(None,None))
            rec['inspection_result']={'finding':finding,'finding_code':code,'verified_claim':claim,
                'verification_standard':'project_inspection_v1','synthetic':True,'source':'sim_inspect'}
            if finding=='synthetic setpoint response':
                rec['inspection_result']['observed_temperature_setpoint']=doc['parameters']['temperature_setpoint']
                rec['inspection_result']['interpretation']='Observed parameter only; infer no confirmed cause or hidden target from this reading.'
        rec["feedback_ids"]=[self._observe(doc,operation_id)]
        rec["after_version"]=doc["state_version"]+1
        rec["after_configuration_version"]=doc["configuration_version"]
        rec["after_operating_mode"]=doc["operating_mode"]

    def apply(self, op, current):
        if not current or current["_rev"] != op["expected_rev"]:
            raise Conflict("device changed before conditional submission")
        payload=json.loads(op["payload_json"])
        if payload["asset_id"] != current["asset_id"]:raise Conflict("wrong device")
        doc=copy.deepcopy(current)
        rec={"operation_id":op["operation_id"],"payload_hash":op["payload_hash"],"target_id":op["target_id"],
             "asset_id":payload["asset_id"],"action":payload["action"],"arguments":payload["arguments"],
             "execution_status":"accepted","effect_status":"pending","before_version":doc["state_version"],
             "before_configuration_version":doc["configuration_version"],"before_operating_mode":doc["operating_mode"],
             "synthetic":True,"scenario_version":doc["scenario_version"],"model_version":"rule_chiller_v1"}
        doc["industrial_operations"][op["operation_id"]]=rec
        delay=self.scenario.get("delay_ticks",0)
        if delay:
            doc["pending_events"].append({"event_id":"event_"+op["operation_id"],"operation_id":op["operation_id"],"due":doc["simulation_time"]+delay})
        else:self._execute(doc,op["operation_id"])
        doc["state_version"]+=1
        r=self.client.put(quote(doc["_id"],safe=""),json=doc)
        if r.status_code==409:raise Conflict("device CAS conflict")
        r.raise_for_status()
        callback=getattr(self,'owned_transition_callback',None)
        if callback:
            doc['_rev']=r.json()['rev']
            callback({'event_id':'control_cas:'+op['operation_id'],
                      'before':copy.deepcopy(current),'after':doc})

    def advance(self, asset_id, *, ticks, event_id, return_transition=False):
        """Trusted scenario scheduler only: explicit, idempotent time progression."""
        if not isinstance(ticks,int) or isinstance(ticks,bool) or not 1 <= ticks <= 100:
            raise ValueError("invalid scenario time advancement")
        if not event_id:raise ValueError("stable scheduler event_id required")
        doc=self.read(asset_id)
        if event_id in doc["applied_event_ids"]:
            return (public_document(doc),None) if return_transition else public_document(doc)
        before=copy.deepcopy(doc)
        doc["simulation_time"]+=ticks
        remaining=[]
        for event in doc["pending_events"]:
            if event["due"] <= doc["simulation_time"]:
                if event["event_id"] not in doc["applied_event_ids"]:
                    self._execute(doc,event["operation_id"])
                    doc["applied_event_ids"].append(event["event_id"])
            else:remaining.append(event)
        doc["pending_events"]=remaining
        doc["applied_event_ids"].append(event_id)
        self._observe(doc,event_id)
        doc["state_version"]+=1
        r=self.client.put(quote(asset_id,safe=""),json=doc)
        if r.status_code==409:raise Conflict("scheduler CAS conflict; retry same event identity after re-read")
        r.raise_for_status()
        # Bind to this exact successful CAS, not a reread which may already
        # include a concurrent external modification.
        doc['_rev']=r.json()['rev']
        public=public_document(doc)
        return (public,{'event_id':event_id,'before':before,'after':doc}) if return_transition else public


RECOVERY_WINDOW_SAMPLES = 3


def valid_running_feedback(sample):
    return (sample.get("quality") == "valid" and sample.get("unit") == "synthetic_flow_units"
            and sample.get("operating_mode") == "RUNNING")


def qualifying_recovery_sample(sample):
    flow = sample.get("flow")
    return valid_running_feedback(sample) and isinstance(flow, (int, float)) and 80 <= flow <= 120


def feedback_window_complete(public_state, *, minimum_samples=RECOVERY_WINDOW_SAMPLES):
    """A decision window needs distinct recent, valid running observations."""
    samples=public_state["observations"][-minimum_samples:]
    return len(samples)==minimum_samples and len({s["timestamp"] for s in samples})==minimum_samples and all(
        valid_running_feedback(s) for s in samples)


def verify_recovery(public_state, *, minimum_samples=RECOVERY_WINDOW_SAMPLES):
    """Rule verifier over visible feedback, separate from execution receipt."""
    return feedback_window_complete(public_state,minimum_samples=minimum_samples) and all(
        qualifying_recovery_sample(s) for s in public_state['observations'][-minimum_samples:])
