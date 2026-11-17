"""Preserve the selected snapshot and bind its larger-cap transport adapter."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'scripts/industrial'))
from local_4b_identity import sha
BASE=ROOT/'artifacts/industrial/normal_primary_20261117'
def main():
    original=BASE/'expert_budget_selection.json';selected=json.loads(original.read_text());assert selected['selected']=='cap16384_max'
    provider=ROOT/'scripts/industrial/run_glm_accounting_only_20261114.py';current=provider.read_text()
    addition="  transport_timeout=300 if self.role=='coordinator' else self.plan.get('expert_http_timeout_seconds',300)\n  if type(transport_timeout) is not int or not 1<=transport_timeout<=900:raise SpendingBlocked('invalid frozen transport timeout')\n"
    assert current.count(addition)==1
    previous=current.replace(addition,'').replace('with httpx.Client(timeout=transport_timeout,transport=', 'with httpx.Client(timeout=300,transport=',1)
    expected=selected['files'][str(provider)];assert hashlib.sha256(previous.encode()).hexdigest()==expected
    snapshot=BASE/'expert_budget_comparison/provider_before_timeout_revision.py'
    with snapshot.open('x') as f:f.write(previous)
    assert sha(snapshot)==expected
    files=dict(selected['files']);del files[str(provider)];files[str(snapshot)]=expected
    for p in [original,provider,ROOT/'scripts/industrial/run_normal_primary_20261117.py',ROOT/'tests/industrial/test_expert_budget_transport_20261117.py',BASE/'expert_budget_transport_tests_v2.xml',Path(__file__).resolve()]:files[str(p)]=sha(p)
    out={**selected,'files':files,'expert_http_timeout_seconds':900,'coordinator_http_timeout_seconds':300,'transport_reason':'Larger expert output ceiling needs a bounded read timeout that can accommodate longer generation. Only wait allowance changes; request bodies and no-retry policy remain fixed.','prior_selection':{'path':str(original),'sha256':sha(original)},'preserved_prior_source':{'original_path':str(provider),'snapshot_path':str(snapshot),'sha256':expected,'same_original_bytes':True},'transport_tests':'21 relevant offline tests passed; actual outbound cap/effort and role-specific timeout checked; not whole repository regression.'}
    for p,h in files.items():assert sha(p)==h,p
    with (BASE/'expert_budget_selection_v2.json').open('x') as f:json.dump(out,f,ensure_ascii=False,indent=2);f.write('\n')
    print({'status':out['status'],'expert_cap':16384,'expert_effort':'max','expert_http_timeout_seconds':900,'prior_source_preserved':True})
if __name__=='__main__':main()
