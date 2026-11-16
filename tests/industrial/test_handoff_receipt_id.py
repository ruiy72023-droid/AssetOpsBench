import pytest
from industrial_agent.runtime import Runtime
from industrial_agent.schemas import Action
from industrial_agent.state.protocol import handoff,receive_handoff
from industrial_agent.state.store import Store


def test_runtime_handoff_receipt_id_persisted_reopen_and_replay(tmp_path):
    path=tmp_path/'state.sqlite';s=Store(path,ephemeral=True);s.create_task('task','SIM_CHILLER_01',[])
    runtime=Runtime.__new__(Runtime);runtime.store=s;state=s.load_task('task')
    runtime.dispatch(Action(task_id='task',state_version=state['state_version'],action='handoff',recipient_role='simulation_maintenance_engineer',reason_code='CAPABILITY_OR_SERVICE_BLOCKED'),state['state_version'])
    pending=s.load_task('task');assert pending['lifecycle']=='HANDOFF_PENDING' and pending['handoff']['status']=='pending' and pending['handoff']['receipt_id'] is None
    hid=pending['handoff']['handoff_id'];receive_handoff(s,'task',hid,synthetic_receipt={'synthetic':True,'receipt_id':'receipt-123'})
    received=s.load_task('task');assert received['lifecycle']=='HANDED_OFF' and received['handoff']['status']=='received' and received['handoff']['receipt_id']=='receipt-123'
    version=received['state_version'];assert receive_handoff(s,'task',hid,synthetic_receipt={'synthetic':True,'receipt_id':'receipt-123'})['state_version']==version
    with pytest.raises(ValueError):receive_handoff(s,'task',hid,synthetic_receipt={'synthetic':True,'receipt_id':'other'})
    s.close();s=Store(path,ephemeral=True);assert s.load_task('task')==received and s.replay('task')==received;s.close()


@pytest.mark.parametrize('receipt',[None,{}, {'synthetic':False,'receipt_id':'x'}, {'synthetic':True}, {'synthetic':True,'receipt_id':' '}, {'synthetic':True,'receipt_id':5}])
def test_invalid_receipts_do_not_mark_received(tmp_path,receipt):
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',[]);handoff(s,'task','CAPABILITY_OR_SERVICE_BLOCKED',['review']);before=s.load_task('task')
    with pytest.raises(ValueError):receive_handoff(s,'task',before['handoff']['handoff_id'],synthetic_receipt=receipt)
    assert s.load_task('task')==before;s.close()


def test_wrong_handoff_id_and_legacy_received_cannot_invent_receipt(tmp_path):
    s=Store(tmp_path/'state.sqlite',ephemeral=True);s.create_task('task','SIM_CHILLER_01',[]);handoff(s,'task','CAPABILITY_OR_SERVICE_BLOCKED',['review']);pending=s.load_task('task')
    with pytest.raises(ValueError):receive_handoff(s,'task','wrong',synthetic_receipt={'synthetic':True,'receipt_id':'receipt-123'})
    legacy=dict(pending['handoff']);legacy.pop('receipt_id');legacy['status']='received'
    s.update_task('task',pending['state_version'],event_id='legacy_received',lifecycle='HANDED_OFF',handoff=legacy);before=s.load_task('task')
    assert before['handoff']['receipt_id'] is None
    with pytest.raises(ValueError):receive_handoff(s,'task',before['handoff']['handoff_id'],synthetic_receipt={'synthetic':True,'receipt_id':'invented'})
    assert s.load_task('task')==before;s.close()
