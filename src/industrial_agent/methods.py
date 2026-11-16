"""Frozen per-run method switches; every variant retains the same write gateway."""
import copy
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Methods:
    explicit_unknown: bool = True
    dependencies: str = 'local'

    def __post_init__(self):
        if type(self.explicit_unknown) is not bool or self.dependencies not in {'none', 'full', 'local'}:
            raise ValueError('invalid method configuration')

    def dump(self):
        return asdict(self)

    def action_schema(self, schema):
        schema = copy.deepcopy(schema)
        if not self.explicit_unknown:
            schema['properties']['action']['enum'].remove('verify_operation')
        return schema

    def observation(self, value):
        if self.explicit_unknown:
            return copy.deepcopy(value)
        uncertain={'pending','submitted','unknown','conflict'}
        if isinstance(value, dict):
            operation='operation_id' in value and ('status' in value or 'execution' in value)
            unresolved=operation and (isinstance(value.get('status'),str) and value['status'] in uncertain or isinstance(value.get('execution'),str) and value['execution'] in uncertain)
            result={}
            for key,item in value.items():
                if unresolved and key in {'verification_evidence','verification_json'}:continue
                if key=='operations' and isinstance(item,dict):
                    result[key]={oid:'unresolved' if isinstance(status,str) and status in uncertain else self.observation(status) for oid,status in item.items()}
                elif operation and key in {'status','execution'} and isinstance(item,str) and item in uncertain:result[key]='unresolved'
                else:result[key]=self.observation(item)
            return result
        if isinstance(value, list):return [self.observation(v) for v in value]
        return value

    def view(self, state):
        state = self.observation(state)
        if self.dependencies == 'none':
            state['plan_nodes'] = []
        state['method_configuration'] = self.dump()
        return state
