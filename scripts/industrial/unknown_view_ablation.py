"""Ablation view: omit typed uncertain execution status, retain real errors.

Never relabel a timeout as a definitive business failure. Internal ledger and
all final gateway checks are unchanged. Failed terminal-no-effect proof stays.
"""
import json
from industrial_agent.methods import Methods


class NoTypedUnknown(Methods):
    def observation(self,value):
        result=super().observation(value)
        if isinstance(result,dict):
            result={k:self._omit(v) for k,v in result.items()}
            result=self._omit(result)
            if 'operation_id' in result and isinstance(value,dict) and value.get('status') in {'unknown','conflict'}:
                proof=value.get('verification_evidence') or value.get('verification_json') or {}
                if isinstance(proof,str):
                    try:proof=json.loads(proof)
                    except ValueError:proof={}
                if proof.get('error_kind'):result['last_request_error']=proof['error_kind']
        return result
    def _omit(self,value):
        if isinstance(value,list):return [self._omit(v) for v in value]
        if not isinstance(value,dict):return value
        out={k:self._omit(v) for k,v in value.items()}
        if 'operation_id' in out:
            for key in ('status','execution'):
                if out.get(key)=='unresolved':out.pop(key)
        if isinstance(out.get('operations'),dict):out['operations']={k:None if v=='unresolved' else v for k,v in out['operations'].items()}
        return out
