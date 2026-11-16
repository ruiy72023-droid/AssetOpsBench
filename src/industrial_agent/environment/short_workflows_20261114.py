"""Explicit fixture preparation and synthetic-user policy; no teacher labels."""
from urllib.parse import quote

from industrial_agent.gateway.workorders import CouchWorkorders


def seed_workorders(run_id, rows):
    if not isinstance(rows,list) or len(rows)>10:raise ValueError('invalid initial workorders')
    prepared=[]
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={'id','description','status'}
                or not isinstance(row['id'],str) or not row['id'].startswith('wo:MAIN:fixture_')
                or row['status'] not in {'WAPPR','APPR','INPRG','COMP','CAN'}
                or not isinstance(row['description'],str) or not 1<=len(row['description'])<=100):
            raise ValueError('invalid initial workorder')
        prepared.append({'_id':row['id'],'type':'workorder','wonum':row['id'].split(':')[-1],
            'siteid':'MAIN','assetnum':'SIM_CHILLER_01','status':row['status'],
            'description':row['description'],'synthetic':True,'fixture_initial_state':True,
            'industrial_operations':{}})
    if len({r['_id'] for r in prepared})!=len(prepared):raise ValueError('duplicate fixture workorder')
    adapter=CouchWorkorders(run_id)
    try:
        for row in prepared:
            current=adapter.read(row['_id'])
            if current:
                if {k:v for k,v in current.items() if k!='_rev'}!=row:raise ValueError('initial workorder differs')
            else:adapter.client.put(quote(row['_id'],safe=''),json=row).raise_for_status()
    finally:adapter.close()


def continue_with_user_policy(runtime,task):
    """Bounded exact approvals; explicit denial is a recorded user cancellation."""
    from industrial_agent.synthetic_user_policy import should_auto_approve
    state=runtime.run()
    while state['lifecycle']=='WAITING_USER':
        question=state.get('pending_question') or {}
        if question.get('kind') not in {'workorder_approval','control_approval'}:break
        policy=task.get('short_workflow_policy',{})
        if policy.get('reject_approval'):
            runtime.event('synthetic_user_rejection',proposal_hash=question['proposal_hash'],synthetic=True)
            runtime.approve_pending('拒绝这份提案并取消本次创建请求。',cancel=True)
            return runtime.state()
        if not should_auto_approve(task,state):break
        previous=sum(__import__('json').loads(line).get('kind')=='synthetic_user_approval'
                     for line in runtime.trace_path.read_text().splitlines())
        if previous>=policy.get('max_approvals',10):break
        runtime.event('synthetic_user_approval',proposal_hash=question['proposal_hash'],synthetic=True)
        runtime.approve_pending('批准当前明确方案 '+question['proposal_hash'])
        state=runtime.run()
    return state
