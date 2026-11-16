"""This file runs in the isolated train interpreter, not the app environment."""
import math
import pytest
torch=pytest.importorskip('torch')
from industrial_agent.training.objectives import group_advantages,clipped_episode_loss,encode_decision


def test_advantage_signs_and_zero_variance():
    a=group_advantages([10,-10,5,-5]);assert a[0]>a[2]>0>a[3]>a[1]
    assert group_advantages([1,1,1,1]).eq(0).all()
    with pytest.raises(ValueError):group_advantages([1])


def test_observations_are_masked_and_episode_tokens_normalized():
    x=torch.tensor([float('nan'),0.,0.],requires_grad=True)
    old=torch.tensor([float('nan'),0.,0.]);mask=torch.tensor([0,1,1])
    loss,metrics=clipped_episode_loss(x,old,mask,1.)
    loss.backward();assert torch.isfinite(loss) and x.grad[0]==0 and x.grad[1]<0
    repeated,_=clipped_episode_loss(torch.zeros(20),torch.zeros(20),torch.ones(20),1.)
    assert repeated==loss.detach() and metrics['valid_tokens']==2


def test_clip_matches_analytic_positive_and_negative_cases():
    new=torch.tensor([math.log(1.5)],requires_grad=True);old=torch.zeros(1);mask=torch.ones(1)
    positive,_=clipped_episode_loss(new,old,mask,2.)
    negative,_=clipped_episode_loss(new,old,mask,-2.)
    assert torch.allclose(positive,torch.tensor(-2.4)) and torch.allclose(negative,torch.tensor(3.))
    positive.backward();assert new.grad==0


def test_parseable_environment_optimization_direction():
    logit=torch.nn.Parameter(torch.tensor(0.));opt=torch.optim.SGD([logit],lr=.1)
    before=float(logit)
    for _ in range(5):
        lp=torch.nn.functional.logsigmoid(torch.stack([logit,-logit]));old=lp.detach().clone()
        advantages=group_advantages([10.,-10.])
        losses=[clipped_episode_loss(lp[i:i+1],old[i:i+1],torch.ones(1),advantages[i])[0] for i in range(2)]
        opt.zero_grad();torch.stack(losses).mean().backward();opt.step()
    assert float(logit)>before


def test_prompt_mask_and_context_overflow_are_explicit():
    class Tokenizer:
        eos_token_id=9
        def apply_chat_template(self,*a,**kw):
            assert kw['enable_thinking'] is False
            return [1,2,3]
        def encode(self,*a,**kw):return [4,5]
    r=encode_decision(Tokenizer(),[{'role':'user','content':'state'}],'{}',6)
    assert r['labels']==[-100,-100,-100,4,5,9]
    with pytest.raises(ValueError,match='no_truncation'):encode_decision(Tokenizer(),[],'{}',5)


def test_full_template_suffix_stays_in_action_loss_and_prompt_remains_masked():
    class Tokenizer:
        eos_token_id=9
        def apply_chat_template(self,messages,**kwargs):
            return [1,2,3] if kwargs['add_generation_prompt'] else [1,2,3,4,5,9,198]
        def encode(self,*args,**kwargs):return [4,5]
    r=encode_decision(Tokenizer(),[{'role':'user','content':'state'}],'{}',7,include_template_suffix=True)
    assert r['labels']==[-100,-100,-100,4,5,9,198]
    with pytest.raises(ValueError,match='overflow'):encode_decision(Tokenizer(),[],'{}',6,include_template_suffix=True)
