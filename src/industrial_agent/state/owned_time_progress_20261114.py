"""Private CAS transition evidence; never inferred from unchanged visible fields."""
import json

from .store import canonical,digest


def ensure_journal(store):
    store.connection.execute('''CREATE TABLE IF NOT EXISTS control_plan_anchors (
        plan_hash TEXT PRIMARY KEY, revision TEXT NOT NULL, document_hash TEXT NOT NULL)''')
    store.connection.execute('''CREATE TABLE IF NOT EXISTS owned_time_transitions (
        event_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, plan_hash TEXT NOT NULL,
        goal_version INTEGER NOT NULL, before_rev TEXT NOT NULL, after_rev TEXT NOT NULL,
        before_hash TEXT NOT NULL, after_hash TEXT NOT NULL, after_json TEXT NOT NULL)''')
    store.connection.execute('''CREATE TABLE IF NOT EXISTS control_plan_history (
        event_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, kind TEXT NOT NULL,
        plan_hash TEXT, previous_plan_hash TEXT, record_json TEXT NOT NULL)''')


def remember_plan(store,state,kind,*,plan=None):
    ensure_journal(store)
    plan=plan or state.get('approved_plan') or {}
    previous=(state.get('approved_plan') or {}).get('hash')
    record={'plan':plan,'approval':state.get('plan_approval'),
            'progress':state.get('plan_progress'),'state_version':state['state_version'],
            'operations':[{k:op[k] for k in ('operation_id','logical_step_key','status','payload_hash','receipt_json','verification_json')}
                          for oid in state['operations'] if (op:=store.operation(oid))['logical_step_key'].startswith(plan.get('hash','missing')+':')]}
    if kind=='proposed':record.update(approval=None,progress=None,operations=[])
    event_id=digest([state['task_id'],kind,record])
    store.connection.execute('INSERT OR IGNORE INTO control_plan_history VALUES (?,?,?,?,?,?)',
        (event_id,state['task_id'],kind,plan.get('hash'),previous,canonical(record)))


def lineage_summary(store,task_id):
    ensure_journal(store)
    rows=store.connection.execute('SELECT * FROM control_plan_history WHERE task_id=? ORDER BY rowid',(task_id,)).fetchall()
    result=[]
    for row in rows:
        record=json.loads(row['record_json']);grant=record.get('approval') or {};progress=record.get('progress') or {}
        result.append({'plan_hash':row['plan_hash'],'previous_plan_hash':row['previous_plan_hash'],
            'event':row['kind'],'record_sha256':digest(record),'approval_id':grant.get('id'),
            'approval_revoked_at_record':grant.get('revoked'),
            'completed_step_count':progress.get('index',0),
            'operation_ids':[op['operation_id'] for op in record['operations']]})
    return result


def record_tick(store,state,transition):
    ensure_journal(store)
    if not transition:return
    plan=state.get('approved_plan') or {};grant=state.get('plan_approval') or {}
    if not plan or grant.get('revoked') or grant.get('plan_hash')!=plan['hash']:return
    before,after=transition['before'],transition['after']
    values=(transition['event_id'],state['task_id'],plan['hash'],state['goal_version'],
            before['_rev'],after['_rev'],digest(before),digest(after),canonical(after))
    store.connection.execute('INSERT INTO owned_time_transitions VALUES (?,?,?,?,?,?,?,?,?)',values)


def proven_tick_document(store,state,content,revision):
    """Require an unbroken full-document chain from the acknowledged snapshot."""
    if not getattr(store,'owned_time_progress',False):return None
    ensure_journal(store)
    plan=state.get('approved_plan') or {};grant=state.get('plan_approval') or {}
    if not plan or grant.get('revoked') or grant.get('plan_hash')!=plan['hash'] or grant.get('goal_version')!=state['goal_version']:return None
    anchor=store.connection.execute('SELECT revision,document_hash FROM control_plan_anchors WHERE plan_hash=?',
        (plan['hash'],)).fetchone()
    if not anchor or not anchor[0]:return None
    target=str(revision)
    rows=store.connection.execute('SELECT * FROM owned_time_transitions WHERE task_id=? AND plan_hash=? AND goal_version=?',
        (state['task_id'],plan['hash'],state['goal_version'])).fetchall()
    by_after={row['after_rev']:row for row in rows};head=by_after.get(target)
    if head is None:return None
    doc=json.loads(head['after_json'])
    from industrial_agent.environment.simulator import public_document
    if public_document(doc)!=content or digest(doc)!=head['after_hash']:return None
    expected_hash=head['after_hash'];visited=set()
    while target!=anchor[0]:
        if target in visited:return None
        visited.add(target);row=by_after.get(target)
        if row is None or row['after_hash']!=expected_hash:return None
        target=row['before_rev'];expected_hash=row['before_hash']
    return doc if expected_hash==anchor[1] else None


def sync_known_wait(store,task_id,content):
    """Publish actual scheduler feedback only when own provenance is proven.

    No operation is verified or executed by this bookkeeping operation.
    """
    from .planning import is_authorized_progress
    from .protocol import record_evidence
    state=store.load_task(task_id)
    if not is_authorized_progress(store,state,content,content['_rev']):return
    record_evidence(store,task_id,'scheduler_feedback',state['asset_id'],content['_rev'],content)
    state=store.load_task(task_id);plan=state.get('approved_plan') or {};progress=state.get('plan_progress') or {}
    if (state.get('plan_approval') or {}).get('revoked'):return
    step_key=plan.get('hash','')+':'+str(progress.get('index'))
    if any(store.operation(oid)['logical_step_key']==step_key and status in {'pending','submitted','unknown'}
           for oid,status in state['operations'].items()):return
    if progress:
        store.update_task(task_id,state['state_version'],event_id='wait_progress:'+digest([plan['hash'],content['_rev']]),
            plan_progress={**progress,'expected_rev':content['_rev']})
