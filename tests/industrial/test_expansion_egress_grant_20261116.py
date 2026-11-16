import importlib.util
import json
from pathlib import Path
import time

import pytest


spec = importlib.util.spec_from_file_location('expansion_granted', Path(__file__).resolve().parents[2] / 'scripts/industrial/run_expansion_granted_20261116.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(gate.campaign, 'OUT', tmp_path)
    (tmp_path / 'manifest.json').write_text('{}')
    scope = {'endpoint':'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions','models':['glm-5.3','glm-5.3-flash']}
    (tmp_path / 'egress_scope.json').write_text(json.dumps(scope))
    grant = {'schema':'expansion_explicit_egress_grant_v1','approved':True,'operation_id':gate.campaign.OP_ID,
             'manifest_sha256':gate.campaign.sha(tmp_path/'manifest.json'),'scope_sha256':gate.campaign.sha(tmp_path/'egress_scope.json'),
             **scope,'approved_batches':[1],'explicit_user_reply':'SYNTHETIC TEST APPROVAL','user_reply_reference':'test-only',
             'expires_unix':time.time()+60}
    return grant, tmp_path/'grant.json'


def test_missing_explicit_grant_blocks(tmp_path):
    with pytest.raises(ValueError, match='pending'):
        gate.require_grant(tmp_path/'missing.json',1)


@pytest.mark.parametrize('change', ['scope_drift','unapproved_batch','missing_user_reply','expired'])
def test_scope_and_actual_reply_are_required(tmp_path,monkeypatch,change):
    grant,path=setup(tmp_path,monkeypatch)
    if change=='scope_drift':grant['scope_sha256']='different'
    elif change=='missing_user_reply':grant['explicit_user_reply']=''
    elif change=='expired':grant['expires_unix']=0
    path.write_text(json.dumps(grant))
    with pytest.raises(ValueError):gate.require_grant(path,2 if change=='unapproved_batch' else 1)
