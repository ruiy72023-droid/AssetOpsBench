"""Verify locked semantic policy and referenced evidence, without mutating it."""
import hashlib,json
from pathlib import Path
R=Path(__file__).resolve().parents[2];O=R/'artifacts/industrial/candidate_v2_semantic_policy_v1_20261109';P=O/'semantic_policy.json';D=O/'semantic_gate_decision.json';sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();policy=json.loads(P.read_text());decision=json.loads(D.read_text());bad=[name for name,h in policy['evidence_sha256'].items() if not (R/name).is_file() or sha(R/name)!=h]
assert not bad, 'frozen evidence changed: '+str(bad)
assert sha(P)==decision['policy_sha256'] and policy['status']=='frozen' and decision['decision']=='semantic_stratified_sample_gate_passed_with_three_named_legacy_source_exceptions'
assert policy['applies_only_to_candidate_sha256']==decision['candidate_data_sha256'] and len(policy['selected_samples'])==27 and [x['candidate_row'] for x in policy['legacy_source_evidence_exception']['cases']]==[22,24,50]
assert policy['candidate_accepted_for_training'] is False and decision['candidate_accepted_for_training'] is False
print(json.dumps({'policy_sha256':sha(P),'evidence_items':len(policy['evidence_sha256']),'mismatches':len(bad),'semantic_sample_gate':'passed_under_frozen_policy','training_data_accepted':False}))
