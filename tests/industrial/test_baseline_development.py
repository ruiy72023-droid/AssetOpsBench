from types import SimpleNamespace
import pytest
from industrial_agent.baseline_development import configure,add_example

@pytest.mark.parametrize('arm,enabled',[('current',False),('thinking',True),('example',False)])
def test_train_arm_sets_explicit_generation(arm,enabled):
    provider=SimpleNamespace(generation_options={})
    configure({'split':'train','model_kind':'local_development'},{'local_development_arm':arm},provider)
    assert provider.generation_options=={'enable_thinking':enabled}

def test_candidate_cannot_silently_change_formal_dev():
    with pytest.raises(ValueError):configure({'split':'dev','model_kind':'untrained_base'},{'local_development_arm':'thinking'},SimpleNamespace())

def test_example_does_not_replace_current_state_or_choose_action():
    rt=SimpleNamespace(coordinator_messages=lambda *a:[{'role':'system','content':'rules'},{'role':'user','content':'current state'}])
    add_example(rt,{'actions':[{'action':'example-only'}]})
    result=rt.coordinator_messages()
    assert result[1]['content']=='current state' and 'example-only' in result[0]['content']

@pytest.mark.parametrize('control,candidate,allowed',[(0,1,True),(1,1,False),(2,1,False)])
def test_confirmation_only_after_paired_program_gain(control,candidate,allowed):
    from industrial_agent.baseline_development import confirmation_allowed
    rows=[{'local_development_arm':arm,'success':i<count} for arm,count in [('current',control),('thinking',candidate)] for i in range(3)]
    assert confirmation_allowed(rows)==allowed
