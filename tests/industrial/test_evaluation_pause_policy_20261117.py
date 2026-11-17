from industrial_agent.evaluation_pause_policy_20261117 import decide


def row(task, success=False, kind='NoProgress', **overrides):
    return {'result':dict(task_id=task, success=success, error=None,
                          inflight=0, stop_reasons=[], **overrides),
            'outcome':{'error_kind':kind}}


def test_two_quality_failures_pause_without_editing_results():
    records=[row('a'),row('b')]
    assert not decide(records[:1])['pause']
    assert decide(records)['reason']=='consecutive_complete_quality_failures'
    assert records[0]['result']['success'] is False
    assert records[1]['result']['stop_reasons']==[]


def test_same_recorded_blocker_across_success_requires_diagnosis():
    assert decide([row('a'),row('b',True),row('c')])['reason']=='repeated_recorded_blocker'
    assert not decide([row('a',kind='A'),row('b',True),row('c',kind='B')])['pause']


def test_interruption_and_transport_failure_not_counted_as_quality_failure():
    interrupted=row('b');interrupted['interrupted']=True
    infrastructure=row('c');infrastructure['result']['stop_reasons']=['unknown_usage']
    assert not decide([row('a'),interrupted,infrastructure])['pause']


def test_known_settled_output_cap_is_still_a_quality_failure():
    capped=row('b');capped['result'].update(error={'kind':'IncompleteResponseError'},
                                         known_output_length_quality_failure=True)
    assert decide([row('a'),capped])['pause']
    capped['result']['known_output_length_quality_failure']=False
    assert not decide([row('a'),capped])['pause']
