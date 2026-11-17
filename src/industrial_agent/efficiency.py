"""Persist bounded no-progress visits across resume, independent of accounting."""
import json

from .state.store import digest


class NoProgress(RuntimeError):
    pass


def fatal(error):
    return (isinstance(error, (NoProgress, ConnectionError, TimeoutError))
            or type(error).__module__.startswith('httpx')
            or type(error).__name__ in {'SpendingBlocked', 'OutputLimitExceeded', 'UsageUnverified', 'IncompleteResponseError'})


def stable(value):
    volatile = {'retrieved_at', 'observed_at', 'at', 'budget', 'state_version',
                'query', 'bm25_score', 'dense_score', 'reranker_score', 'retrieval_ranks'}
    if isinstance(value, dict):
        return {k: stable(v) for k, v in value.items() if k not in volatile}
    if isinstance(value, list):
        return [stable(v) for v in value]
    return value


class LoopGuard:
    def __init__(self, store):
        self.store = store
        store.connection.execute('CREATE TABLE IF NOT EXISTS efficiency_visits '
                                 '(task TEXT,scope TEXT,fingerprint TEXT,visits INTEGER,PRIMARY KEY(task,scope,fingerprint))')
        store.connection.execute('CREATE TABLE IF NOT EXISTS efficiency_observations '
                                 '(task TEXT,identity TEXT,PRIMARY KEY(task,identity))')
        store.connection.execute('CREATE TABLE IF NOT EXISTS efficiency_invalid '
                                 '(task TEXT,scope TEXT,identity TEXT,PRIMARY KEY(task,scope,identity))')

    def repeated_invalid(self, scope, message):
        if not message:return False
        if message.get('tool_calls'):
            value=[c.get('function') for c in message['tool_calls']]
        else:
            value=message.get('content')
            try:value=json.loads(value)
            except (ValueError,TypeError):pass
        identity=digest(stable(value))
        inserted=self.store.connection.execute('INSERT OR IGNORE INTO efficiency_invalid VALUES (?,?,?)',('task',scope,identity)).rowcount
        return inserted==0

    def observe(self, role, name, result):
        if isinstance(result, dict) and ('error' in result or 'error_kind' in result):
            return
        if name.startswith(('propose_', 'execute_')):
            return  # Canonical proposal/operation state is checked separately.
        if name=='search_fault_docs':
            return  # Only new source content/versions count; rankings/query wording do not.
        identity = digest([role, name, stable(result)])
        self.store.connection.execute('INSERT OR IGNORE INTO efficiency_observations VALUES (?,?)', ('task', identity))

    def before_model(self, scope, state, device, *, limit=3, workorder_intent=None, source_delivery=None):
        if workorder_intent is not None and (scope != 'expert:workorder' or workorder_intent not in
                {'read_or_propose', 'execute_workorder', 'execute_control_plan'}):
            raise ValueError('progress context requires a canonical workorder intent')
        evidence = sorted({(e['source_tool'], e['source_id'], e['source_version'], e['content_hash'])
                           for e in state.get('evidence', {}).values()
                           if e['source_tool'] != 'search_fault_docs_result'})
        proposal = state.get('proposal') or {}
        plan = state.get('approved_plan') or {}
        facts = {k: state.get(k) for k in ('goal_version', 'permissions', 'constraints', 'lifecycle',
                 'operations', 'business_versions', 'plan_progress', 'environment_feedback', 'pending_question')}
        facts.update(evidence=evidence, device=stable(device),
                     proposal=[proposal.get('payload'), proposal.get('expected_rev')],
                     plan=[plan.get('steps'), plan.get('initial_rev')],
                     approval=state.get('approval'), plan_approval=state.get('plan_approval'))
        # Dependency repair can make the same concrete proposal actionable
        # without changing any evidence or payload. Credit its actual binding
        # and readiness, not narrative text, new IDs or accumulated old nodes.
        current_hashes={value.get('hash') for value in (proposal,plan) if value.get('hash')}
        dependencies=[]
        for node in state.get('plan_nodes',[]):
            if node['id'].startswith('expert:'):
                identity=node['id']
            elif node.get('proposal_hash') in current_hashes:
                identity='current:'+node['proposal_hash']
            else:
                continue
            dependencies.append([identity,node.get('status'),node.get('goal_version'),
                sorted(node.get('dependencies',[])),node.get('evidence_versions',{}),node.get('business_versions',{})])
        facts['active_dependencies']=sorted(dependencies,key=lambda item:item[0])
        # A validated delegation can change the available decision without
        # changing device state: executing the old plan and proposing the next
        # plan are distinct decisions. Count each canonical intent separately,
        # persist its old visits, and never credit free text or subtask IDs.
        if workorder_intent is not None:
            facts['workorder_intent']=workorder_intent
        if source_delivery is not None:
            if scope not in {'expert:knowledge','expert:monitoring','expert:workorder'}:
                raise ValueError('original delivery progress belongs to an expert')
            delivered=set()
            for identity in source_delivery:
                if len(identity)!=3:
                    raise ValueError('invalid original delivery identity')
                eid,content_hash,version=identity
                source=state.get('evidence',{}).get(eid,{})
                if (source.get('source_tool')!='search_fault_docs'
                        or source.get('content_hash')!=content_hash or source.get('source_version')!=version):
                    raise ValueError('original delivery must match actual saved manual version')
                delivered.add((eid,content_hash,version))
            # Versioned originals supplied to this expert are distinct from
            # new world facts. A repeated read of the same set is not progress;
            # no subtask ID, instruction wording or timestamp enters this key.
            facts['source_delivery']=sorted(delivered)
        observations = [row[0] for row in self.store.connection.execute(
            'SELECT identity FROM efficiency_observations WHERE task=? ORDER BY identity', ('task',))]
        fingerprint = digest([facts, observations])
        with self.store.transaction() as db:
            row = db.execute('SELECT visits FROM efficiency_visits WHERE task=? AND scope=? AND fingerprint=?',
                             ('task', scope, fingerprint)).fetchone()
            count = row[0] if row else 0
            if count >= limit:
                raise NoProgress('no new evidence, business state or distinct tool observation; repeated/oscillating decision blocked before generation')
            db.execute('INSERT OR REPLACE INTO efficiency_visits VALUES (?,?,?,?)', ('task', scope, fingerprint, count + 1))
        return fingerprint


def factual_summary(state):
    """No paid generation and no inferred repair/completion claim."""
    counts = {}
    labels={'pending':'准备执行','submitted':'执行在途','unknown':'执行结果待核验',
            'succeeded':'已核验执行','failed':'已有失败回执','conflict':'存在冲突'}
    for status in state.get('operations', {}).values():
        label=labels.get(status,'其他已记录状态')
        counts[label] = counts.get(label, 0) + 1
    phases={'COMPLETED':'流程已结束，具体效果以核验记录为准','WAITING_USER':'等待用户补充或批准',
            'WAITING_EXTERNAL':'等待外部反馈','HANDOFF_PENDING':'等待人工接收交接',
            'HANDED_OFF':'交接已有接收记录','CANCELLED':'任务已取消'}
    text = '本任务限于程序仿真。' + phases.get(state['lifecycle'],'流程暂停') + '。'
    text += '已保存证据' + str(len(state.get('evidence', {}))) + '条；操作状态统计：' + json.dumps(counts, ensure_ascii=False) + '。'
    question = state.get('pending_question') or {}
    if question.get('question'):
        text += question['question']
    if state.get('handoff'):
        text += '交接已有接收记录。' if state['handoff']['status']=='received' else '交接尚待接收。'
    return text
