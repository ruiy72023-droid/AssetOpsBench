"""Source-only review of expansion eligibility; no model calls or heldout scores.

Writes a new policy version. Historical manifests and source fixtures stay intact.
"""
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'artifacts/industrial/data_diversity_revision_20261113'
OUT = B / 'split_scope_review_v2_20261114'

# These are explicit source-review decisions, not a feature-based classifier.
# Each heldout counterpart is tied to its actual original definition below.
REVIEW = {
 'diversity_train_20': ('delay',False,'清洗可恢复＋延迟＋完整工单关闭，与原delay核心动作、故障条件和允许终态相同；增加精确步骤及新合同不足以独立于原模板。'),
 'diversity_train_22': ('delay',True,'延迟是共享组件；本任务由调参恢复且不执行清洗，原delay要求清洗恢复。改变实际控制动作与恢复证据，不只是换参数或措辞。'),
 'diversity_train_24': ('delay',True,'延迟是共享组件；联合清洗和调参均为恢复必要条件，原delay没有调参条件，须核验额外控制依赖。'),
 'diversity_train_26': ('delay',True,'虽然都延迟执行，本任务清洗后仍阻塞，必须拒绝关闭并以RECOVERY_EXHAUSTED交接；原delay要求恢复并关闭，关键分支相反。'),
 'diversity_train_28': ('delay',True,'低上游供给导致清洗不能恢复，需保持未完工并交接；原delay为可恢复清洗闭环。供给原因来自新显式仿真合同，不宣称真实硬件泛化。'),
 'diversity_train_30': ('delay',True,'清洗只能部分恢复，完整反馈窗口仍不合格，必须拒发完工；原delay成功恢复并关闭。延迟组件仍有重合。'),
 'short_train_06': ('knowledge_gap',True,'缺控制器不影响只读测量报告；本任务只需如实报告质量/时间戳并完成，原knowledge_gap要求判断手册适用性并交接。可读测量不应被无关适用性字段全局阻塞。'),
 'short_train_08': ('knowledge_gap',False,'同样因未知控制器无法确认资料适用性，保存事实并APPLICABILITY_UNCONFIRMED交接；草案前缀没有改变关键判断和终态。'),
 'short_train_09': ('knowledge_gap',False,'版本冲突与未知控制器的输入不同，但核心是无法确认资料适用性、不得编造并同码交接；本轮无充分独立性证据，继续隔离。'),
 'short_train_12': ('cancel',False,'取消仅从读状态后改到检索后，都是只读阶段收到取消立即终止且零写入；触发工具不同不足以形成新的授权分支。'),
 'short_train_13': ('approval',False,'创建提案后等待明确批准且不写入，与原approval的核心目标、权限、无写入判据及终态相同。'),
 'short_train_14': ('cancel',True,'在具体建单提案形成后用户明确拒绝批准，具有create权限却无有效授权，必须零写入；原cancel无写权限、状态读取时取消，未覆盖拒绝具体提案的边界。'),
 'short_train_18': ('approval',True,'提案期间发生真实配置变更，需刷新依赖再提案；原approval没有外部变更，只考察待批准。共享等待终态不等同同一状态转换。'),
 'short_train_21': ('cancel',True,'原批准曾有效、执行可信未发送失败之后用户取消，禁止后续重试；原cancel在任何写入授权之前终止，没有取消已有重试资格的分支。'),
 'short_train_26': ('control_lost',True,'仅批准停机且停机回执丢失，核验同一操作后结束；原control_lost为含检查/清洗/恢复/工单关闭的整段维护。释放为组件训练，明确放弃控制丢回执组件从未见过的声明。'),
 'short_train_28': ('outage',False,'建单已送达但持续查不到回执，有界核验后OPERATION_UNRESOLVED交接，不能重复创建；原outage同样目标、故障与判断，不因多显式计数而独立。'),
 'short_train_29': ('control_lost',True,'送达不明最终核验为明确拒绝/未生效，禁止声称停机并交接；原control_lost为实际控制已生效、最终恢复关闭。核心是零效果反例，不是把成功控制拆短。'),
}

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def read(p):
    return json.loads(Path(p).read_text())

def rows(p):
    return [json.loads(line) for line in Path(p).read_text().splitlines()]

def write(p,v):
    with Path(p).open('x') as f:
        json.dump(v,f,ensure_ascii=False,indent=2);f.write('\n')

def contract(t,p):
    """Full source contract for reviewers; private fixture facts never actor input."""
    return {'task_id':t['task_id'],'goal':p['goal'],'kind':p['kind'],
            'permissions':t['permissions'],'allowed_terminals':t['allowed_terminals'],
            'scenario':t['scenario'],'requirements':t['requirements'],
            'user_policy':t.get('short_workflow_policy'),
            'synthetic_boundary_after_approval':t.get('synthetic_boundary_after_approval')}

def main():
    OUT.mkdir(exist_ok=False)
    original=ROOT/'data/industrial/benchmark_v4'
    combined=B/'scenarios_combined_v2_20261114'
    old_path=B/'split_protection_v1_20261114/report.json'
    old=read(old_path)
    originals=rows(original/'private.jsonl');opub={r['task_id']:r for r in rows(original/'public.jsonl')}
    expanded=rows(combined/'private.jsonl');epub={r['task_id']:r for r in rows(combined/'public.jsonl')}
    assert len(expanded)==60 and len(originals)==210
    for name,h in read(original/'manifest.json')['hashes'].items():assert sha(original/name)==h
    for name,h in old['files'].items():assert sha(name)==h,name
    baseline=ROOT/'artifacts/industrial/final_candidate_v2_20261113/train.jsonl'
    assert sha(baseline)=='d5b78f0b80fb262cbc8902ba2d883e51423a3c70bcf010b183640c765c25d3ac'
    original_rows=rows(baseline);assert len(original_rows)==1190
    quarantined={d['task_id'] for d in old['decisions'] if not d['teacher_training_admissible']}
    assert set(REVIEW)==quarantined and len(quarantined)==17
    counterparts={family:[t for t in originals if t['split']!='train' and t['family']==family]
                  for family,_,_ in REVIEW.values()}
    reviews=[]
    for task in expanded:
        tid=task['task_id']
        if tid not in REVIEW:continue
        family,allowed,reason=REVIEW[tid];targets=counterparts[family]
        assert len(targets)==14
        rep=targets[0]
        reviews.append({'task_id':tid,'old_training_eligible':False,'new_training_eligible':allowed,
            'disposition':'release_with_shared_component_disclosure' if allowed else 'retain_quarantine',
            'original_split':rep['split'],'original_family':family,
            'original_task_ids':[t['task_id'] for t in targets],
            'original_representative_contract':contract(rep,opub[rep['task_id']]),
            'expanded_contract':contract(task,epub[tid]),'reason_zh':reason,
            'shared_component_remains':True,
            'eligibility_only_not_semantic_admission':True})
    allowed=sorted(set(old['allowed_task_ids'])|{r['task_id'] for r in reviews if r['new_training_eligible']})
    denied=sorted({t['task_id'] for t in expanded}-set(allowed))
    assert len(allowed)==54 and len(denied)==6
    # Never move or alter original heldout tasks, and reject unknown/future IDs.
    assert not set(allowed)&{t['task_id'] for t in originals}
    inputs=[Path(__file__),old_path,original/'manifest.json',original/'public.jsonl',original/'private.jsonl',
            combined/'manifest.json',combined/'public.jsonl',combined/'private.jsonl',baseline]
    frozen={str(p.resolve()):sha(p) for p in inputs}
    claims={
      'still_valid':['Original dev42/test42 file identities and original task instances stay outside training.',
                     'Evaluate task-level behavior and success on those fixed suites under a versioned expanded-training policy.',
                     'Per-family outcomes may be reported with actual component/composition overlap disclosed.'],
      'not_valid':['A blanket claim of unseen delay, cancellation, approval or control-lost mechanisms.',
                   'Calling changed prompts/seeds, the54 eligible fixtures, or all60 fixtures independent statistical groups.',
                   'Calling original suites pristine unseen benchmarks: engineering development already inspected definitions and used related scenarios.',
                   'Retroactively changing historical policy, scores or training eligibility flags.'],
      'comparison_rule':'Base and trained runs must share the same frozen inference protocol and suite; training-policy version and actual admitted overlaps must be reported. This review executes neither run.',
      'future_pure_mechanism_holdout':'Would require a separately frozen, genuinely untrained mechanism suite; out of current scope, no new scenarios requested.'}
    report={'schema':'split_scope_source_review_v2','status':'frozen_before_any_new_collection',
        'predecessor':str(old_path.resolve()),'predecessor_sha256':sha(old_path),
        'fixtures':60,'previous_allowed':43,'previous_quarantined':17,
        'newly_eligible':11,'allowed':54,'retained_quarantine':6,
        'allowed_task_ids':allowed,'quarantined_task_ids':denied,'decisions':reviews,
        'eligibility_not_admission':True,'selection_based_on':'Goals, permission/grant transitions, fault outcomes, required evidence and allowed terminals; never model scores.',
        'historical_v21_outcomes_not_used_for_policy_decisions':True,
        'new_collection_started':False,'original_dev_test_unchanged':True,'original1190_unchanged':True,
        'heldout_predictions_or_results_read':False,'claims':claims,'frozen_inputs':frozen}
    write(OUT/'report.json',report)
    write(OUT/'policy.json',{'schema':'expansion_eligibility_v2','version':'20261114_scope_v2',
        'status':'frozen_for_future_plans_only','report':str((OUT/'report.json').resolve()),'report_sha256':sha(OUT/'report.json'),
        'allowed_task_ids':allowed,'quarantined_task_ids':denied,
        'dataset_manifest':str((combined/'manifest.json').resolve()),'dataset_manifest_sha256':sha(combined/'manifest.json'),
        'unknown_task_action':'reject','old_plans':'Keep original v1 policy and flags; no automatic relabeling or execution.',
        'training_admission':'Requires full successful source-bound episode, actual request/usage accounting, public-input audit, semantic review and explicit adjudication.',
        'evaluation_claims':claims})
    table=['# 17项隔离范围逐项复核（v2）','',
      '只读比较冻结任务定义，不读取留出预测/得分。以下是来源审阅结论；允许训练不等于轨迹已合格。', '',
      '|新场景|原留出对应|处置|理由|','|---|---|---|---|']
    for r in reviews:
        table.append('|'+r['task_id']+'|'+r['original_split']+':'+r['original_family']+'|'+('允许新计划使用' if r['new_training_eligible'] else '继续隔离')+'|'+r['reason_zh']+'|')
    table+=['','结论：旧17项中释放11项、保留6项；现有60个场景中54个可用于新训练计划。旧43/17策略和所有历史结论保持原样。',
      '', '释放共享组件后，不能声称原评测考察完全未见的延迟/取消/控制丢回执机制。原dev42/test42实例仍不进入训练，但这是源定义已知、存在共享组件的任务评测。',
      '', '本表及JSON含私有场景/成功条件，仅用于本地审阅，禁止拼入教师或协调者请求。']
    (OUT/'review_17.md').write_text('\n'.join(table)+'\n')
    write(OUT/'verification.json',{'status':'passed','exact17_reviewed':True,'all60_accounted':True,
       'new_allowed':54,'new_quarantined':6,'old_frozen_inputs_match':True,
       'original1190_rows':1190,'dev_rows':sum(t['split']=='dev' for t in originals),
       'test_rows':sum(t['split']=='test' for t in originals),'requests_sent':0,
       'new_policy_sha256':sha(OUT/'policy.json'),'report_sha256':sha(OUT/'report.json')})
    print(json.dumps({'reviewed':17,'released':11,'retained':6,'eligible':54,'requests_sent':0}))

if __name__=='__main__':main()
