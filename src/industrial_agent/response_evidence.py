"""Offline evidence grading: a provider model label never proves backend weights."""
import base64
import hashlib
import json
from .contract_probe import sha


def _unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise ValueError('duplicate JSON key')
        out[k]=v
    return out


def verify(receipt,case):
    requested=case['body']['model'];declared=receipt.get('data',{}).get('model')
    result={'requested_model':requested,'saved_declared_model':declared,
        'backend_model_verified':False,'new_api_requests':0,
        'limitation':'Provider label and local decoding cannot attest backend weights; provider-side routing confirmation is required.'}
    encoded=receipt.get('original_response_body_b64')
    if not encoded:
        return {**result,'status':'historical_evidence_incomplete','issues':['original_response_bytes_missing']}
    issues=[]
    try:
        raw=base64.b64decode(encoded,validate=True)
        data=json.loads(raw,object_pairs_hook=_unique)
        if not isinstance(data,dict) or not isinstance(data.get('model'),str):raise ValueError('outer model missing')
    except (ValueError,TypeError,UnicodeError):
        return {**result,'status':'evidence_inconsistent','issues':['invalid_or_ambiguous_raw_response']}
    digest=hashlib.sha256(raw).hexdigest()
    if receipt.get('raw_response_sha256')!=digest:issues.append('raw_response_sha_mismatch')
    if data!=receipt.get('data'):issues.append('raw_vs_saved_json_mismatch')
    expected=sha(case['body'])
    if case.get('body_sha256')!=expected or receipt.get('wire_body_sha256')!=expected:
        issues.append('request_body_evidence_mismatch')
    audit=receipt.get('response_read_audit') or {}
    if (audit.get('raw_body_sha256_before_sdk_parse')!=digest
            or audit.get('raw_body_sha256_after_sdk_parse')!=digest
            or audit.get('raw_body_unchanged_by_sdk') is not True):issues.append('sdk_raw_bytes_evidence_mismatch')
    if (audit.get('raw_outer_model_before_sdk_parse')!=data['model']
            or audit.get('sdk_object_model')!=data['model']
            or audit.get('sdk_parse_error_kind') is not None):issues.append('sdk_parser_evidence_mismatch')
    return {**result,'raw_declared_model':data['model'],
        'status':'evidence_inconsistent' if issues else 'provider_label_matches_request' if data['model']==requested else 'provider_label_mismatch',
        'issues':issues}
