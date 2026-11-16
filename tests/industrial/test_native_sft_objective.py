"""CPU numerical comparisons with the actual pinned upstream SFT loss."""
import pytest

pytest.importorskip('verl')
import torch
from torch.utils.data import DataLoader, DistributedSampler
from verl.workers.roles.utils.losses import sft_loss


def test_native_loss_matches_action_token_mean_and_masks_every_observation():
    first=torch.tensor([1.,2.,3.,4.,5.],requires_grad=True)
    second=torch.tensor([6.,7.,8.,9.,10.,11.,12.],requires_grad=True)
    logs=torch.nested.as_nested_tensor([first,second],layout=torch.jagged)
    masks=torch.nested.as_nested_tensor([torch.tensor([0.,0.,0.,1.,1.]),torch.tensor([0.,0.,0.,1.,1.,1.,1.])],layout=torch.jagged)
    loss,_=sft_loss(None,{'log_probs':logs},{'loss_mask':masks,'dp_size':1,'batch_num_tokens':6})
    expected=-(first[2:4].sum()+second[2:6].sum())/6
    assert torch.allclose(loss,expected)
    decision_mean=-(first[2:4].mean()+second[2:6].mean())/2
    assert not torch.allclose(loss,decision_mean)
    loss.backward()
    assert first.grad.tolist()==pytest.approx([0.,0.,-1/6,-1/6,0.])
    assert second.grad.tolist()==pytest.approx([0.,0.,-1/6,-1/6,-1/6,-1/6,0.])


def test_matched_sampler_and_batch_cover_every_frozen_decision_without_tail_loss():
    data=list(range(1354))
    sampler=DistributedSampler(data,num_replicas=1,rank=0,shuffle=True,drop_last=True)
    for epoch in (0,1):
        sampler.set_epoch(epoch)
        native=[int(i) for batch in DataLoader(data,batch_size=2,sampler=sampler,drop_last=True) for i in batch]
        custom=torch.randperm(len(data),generator=torch.Generator().manual_seed(epoch)).tolist()
        assert native==custom and sorted(native)==data
    assert sum(len(batch) for batch in DataLoader(data,batch_size=8,sampler=sampler,drop_last=True))==1352


@pytest.mark.parametrize('rewards',[[10.,-5.,3.,0.],[1.,1.,1.,1.],[0.,1e-7,2e-7,3e-7]])
def test_custom_formal_advantage_matches_official_grpo_sample_std(rewards):
    import numpy as np
    from verl.trainer.ppo.core_algos import compute_grpo_outcome_advantage
    from industrial_agent.training.objectives import group_advantages
    reward_tokens=torch.tensor(rewards)[:,None]
    native,_=compute_grpo_outcome_advantage(reward_tokens,torch.ones_like(reward_tokens),np.array(['same_task']*4))
    actual=group_advantages(rewards,epsilon=1e-6,correction=1)
    assert torch.equal(native[:,0],actual)


def test_fused_sft_adapter_preserves_full_lengths_native_loss_and_gradients():
    from types import SimpleNamespace
    from industrial_agent.training.verl_sft_compat import fused_sft_outputs
    torch.manual_seed(37)
    lengths=[7,5]
    ids=torch.nested.as_nested_tensor([torch.tensor([1,2,3,4,5,6,7]),torch.tensor([2,1,4,6,3])],layout=torch.jagged)
    masks=torch.nested.as_nested_tensor([torch.tensor([0,0,0,0,1,1,1]),torch.tensor([0,0,0,1,1])],layout=torch.jagged)
    logits=torch.randn(2,7,13,requires_grad=True)
    labels=torch.roll(torch.nested.to_padded_tensor(ids,padding=0),-1,dims=-1)
    logps=logits.log_softmax(-1).gather(-1,labels.unsqueeze(-1)).squeeze(-1)
    data={'input_ids':ids,'loss_mask':masks,'dp_size':1,'batch_num_tokens':5}
    output=fused_sft_outputs(SimpleNamespace(log_probs=logps),data)
    loss,_=sft_loss(None,output,data)
    flat_logits=torch.cat([logits[i,:n] for i,n in enumerate(lengths)])
    flat_labels=torch.roll(ids.values(),-1,0)
    reference_logps=flat_logits.log_softmax(-1).gather(-1,flat_labels[:,None]).squeeze(-1)
    expected=-(reference_logps*torch.roll(masks.values(),-1,0)).sum()/5
    assert torch.equal(loss,expected)
    actual_grad=torch.autograd.grad(loss,logits,retain_graph=True)[0]
    expected_grad=torch.autograd.grad(expected,logits)[0]
    assert torch.equal(actual_grad,expected_grad)
    assert output['log_probs'].offsets().tolist()==[0,7,12]
    with pytest.raises(ValueError,match='every original token'):
        fused_sft_outputs(SimpleNamespace(log_probs=logps[:,:4]),data)


def test_native_torch_chunked_head_matches_dense_action_mask_gradients():
    from verl.utils.experimental.torch_functional import FusedLinearForPPO
    torch.manual_seed(91)
    hidden=torch.randn(2,7,11,requires_grad=True)
    head=torch.randn(17,11,requires_grad=True)
    labels=torch.randint(17,(2,7))
    action_mask=torch.tensor([[0,0,0,1,1,1,0],[0,0,0,0,1,1,0]])
    fused,_=FusedLinearForPPO(chunk_size=3)(hidden,head,labels)
    dense=(hidden@head.t()).log_softmax(-1).gather(-1,labels.unsqueeze(-1)).squeeze(-1)
    loss=-(fused*action_mask).sum()/action_mask.sum()
    reference=-(dense*action_mask).sum()/action_mask.sum()
    assert torch.allclose(loss,reference,atol=1e-6)
    actual=torch.autograd.grad(loss,(hidden,head),retain_graph=True)
    expected=torch.autograd.grad(reference,(hidden,head))
    for a,b in zip(actual,expected):assert torch.allclose(a,b,atol=1e-6)
