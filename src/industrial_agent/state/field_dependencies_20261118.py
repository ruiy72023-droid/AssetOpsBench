"""Field-scoped guards for candidate observations; exact writes remain revision-bound.

Observation evidence is immutable in this opt-in policy. Old reports keep their
original IDs/hashes. No plan, approval, receipt or expert result is regenerated.
"""
from .store import digest

VERSION='candidate_observation_fields_v1_20261118'
OBSERVATIONS={'sim_read_state','numeric_quality_stats','scheduler_feedback'}
VOLATILE={'_rev','state_version','simulation_time','observations'}
REQUIRED={'asset_id','_rev','state_version','simulation_time','configuration_version',
          'operating_mode','parameters','equipment','alarms','control_points',
          'scenario_version','model_version','observations','synthetic'}

def enabled(store):return getattr(store,'candidate_dependency_policy',None)==VERSION

def decision_fields(document):
    if not isinstance(document,dict) or not REQUIRED.issubset(document):return None
    obs=document['observations']
    if not isinstance(obs,list) or any(not isinstance(o,dict) for o in obs):return None
    # Timestamps/IDs do not alter the measured value. Their ordering, distinct
    # window size and quality DO matter; recovery certificates stay exact.
    if any(not {'timestamp','id','quality','flow','unit','operating_mode'}.issubset(o) for o in obs):return None
    timestamps=[o['timestamp'] for o in obs]
    try:ordered=all(a<b for a,b in zip(timestamps,timestamps[1:]))
    except TypeError:return None
    values=[{k:v for k,v in o.items() if k not in {'timestamp','id'}} for o in obs]
    unique={digest(o):o for o in values}
    return {'device':{k:v for k,v in document.items() if k not in VOLATILE},
            'observed_value_classes':[unique[k] for k in sorted(unique)],
            'last_three_values':values[-3:],
            'distinct_window_size':min(3,len(set(timestamps))),
            'timestamps_strictly_increasing':ordered}

def decision_guard(document):
    fields=decision_fields(document)
    return digest(fields) if fields is not None else None

def guard_key(object_id):return object_id+':candidate_observation_fields'

def applicability_key(object_id):return object_id+':knowledge_applicability_fields'

def applicability_guard(document):
    return digest({k:document[k] for k in ['asset_id','equipment','configuration_version','control_points','scenario_version','model_version']})

def ensure(store):
    store.connection.execute('''CREATE TABLE IF NOT EXISTS evidence_field_guards (
        evidence_id TEXT PRIMARY KEY,content_hash TEXT NOT NULL,source_version TEXT NOT NULL,
        object_id TEXT NOT NULL,guard_value TEXT NOT NULL)''')

def save_guard(store,evidence,document):
    value=decision_guard(document)
    if value is None or document['asset_id']!=evidence['source_id'] or str(document['_rev'])!=evidence['source_version']:return
    ensure(store)
    store.connection.execute('INSERT OR REPLACE INTO evidence_field_guards VALUES (?,?,?,?,?)',
        (evidence['id'],evidence['content_hash'],evidence['source_version'],evidence['source_id'],value))

def evidence_guard(store,evidence):
    ensure(store)
    r=store.connection.execute('SELECT * FROM evidence_field_guards WHERE evidence_id=?',(evidence['id'],)).fetchone()
    if r and r['content_hash']==evidence['content_hash'] and r['source_version']==evidence['source_version']:
        return guard_key(r['object_id']),r['guard_value']
    return None

def candidate_report(role,result,evidence):
    if role not in {'monitoring','knowledge'} or result.get('execution'):return False
    if any(h.get('status')=='verified_synthetic' for h in result.get('hypotheses',[])):return False
    cited=set(result.get('evidence_ids',[]))
    for h in result.get('hypotheses',[]):cited.update(h.get('support_ids',[])+h.get('contradict_ids',[]))
    return not any(evidence.get(eid,{}).get('source_tool') in {'verify_feedback','sim_get_operation'} for eid in cited)
