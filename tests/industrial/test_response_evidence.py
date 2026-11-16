import base64
import copy
import hashlib
import json
import pytest
from industrial_agent.contract_probe import sha
from industrial_agent.response_evidence import verify


def fixture(model='glm-5.2'):
    case={'body':{'model':'glm-5.2','max_tokens':2048}}
    case['body_sha256']=sha(case['body'])
    data={'model':model,'choices':[]};raw=json.dumps(data).encode();h=hashlib.sha256(raw).hexdigest()
    receipt={'data':data,'original_response_body_b64':base64.b64encode(raw).decode(),
        'raw_response_sha256':h,'wire_body_sha256':case['body_sha256'],
        'response_read_audit':{'raw_body_sha256_before_sdk_parse':h,'raw_body_sha256_after_sdk_parse':h,
        'raw_body_unchanged_by_sdk':True,'raw_outer_model_before_sdk_parse':model,
        'sdk_object_model':model,'sdk_parse_error_kind':None}}
    return receipt,case


@pytest.mark.parametrize('model,status',[('glm-5.2','provider_label_matches_request'),('glm-5.3','provider_label_mismatch')])
def test_matching_label_never_proves_backend_weights(model,status):
    r,c=fixture(model);result=verify(r,c)
    assert result['status']==status and result['backend_model_verified'] is False


@pytest.mark.parametrize('field',['raw_response_sha256','wire_body_sha256','data','response_read_audit'])
def test_independent_layers_cannot_be_silently_replaced(field):
    r,c=fixture();r[field]={} if isinstance(r[field],dict) else 'changed'
    assert verify(r,c)['status']=='evidence_inconsistent'


def test_duplicate_outer_model_is_not_resolved_by_last_key_wins():
    r,c=fixture();r['original_response_body_b64']=base64.b64encode(b'{"model":"glm-5.2","model":"glm-5.3"}').decode()
    assert verify(r,c)['status']=='evidence_inconsistent'


def test_old_parsed_json_is_not_promoted_to_complete_byte_evidence():
    r,c=fixture();r.pop('original_response_body_b64')
    assert verify(r,c)['status']=='historical_evidence_incomplete'
