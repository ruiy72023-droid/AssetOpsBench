"""Experimental FP32 master AdamW for BF16 parameters; NOT a formal optimizer."""
import math,torch
from torch.optim import Optimizer

class FP32MasterAdamW(Optimizer):
 def __init__(self,params,lr=1e-3,betas=(.9,.999),eps=1e-8,weight_decay=.01):
  if lr<0 or eps<0 or not 0<=betas[0]<1 or not 0<=betas[1]<1 or weight_decay<0:raise ValueError('invalid AdamW configuration')
  super().__init__(params,dict(lr=lr,betas=betas,eps=eps,weight_decay=weight_decay))
 @torch.no_grad()
 def step(self,closure=None):
  loss=None
  if closure is not None:
   with torch.enable_grad():loss=closure()
  for group in self.param_groups:
   lr,wd,eps=group['lr'],group['weight_decay'],group['eps'];b1,b2=group['betas']
   for p in group['params']:
    if p.grad is None:continue
    if p.grad.is_sparse:raise RuntimeError('sparse gradients unsupported')
    state=self.state[p]
    if not state:
     state['step']=0;state['master']=p.detach().to(torch.float32).clone();state['exp_avg']=torch.zeros_like(state['master']);state['exp_avg_sq']=torch.zeros_like(state['master'])
    state['step']+=1;t=state['step'];g=p.grad.detach().to(torch.float32);master=state['master'];avg=state['exp_avg'];sq=state['exp_avg_sq'];master.mul_(1-lr*wd);avg.lerp_(g,1-b1);sq.mul_(b2).addcmul_(g,g,value=1-b2);denom=sq.sqrt().div_(math.sqrt(1-b2**t)).add_(eps);master.addcdiv_(avg,denom,value=-lr/(1-b1**t));p.copy_(master.to(p.dtype))
  return loss
 def load_state_dict(self,state_dict):
  # Optimizer.load_state_dict normally casts float state to BF16 parameter dtype.
  # Restore original FP32 checkpoint tensors after PyTorch remaps parameter IDs.
  super().load_state_dict(state_dict)
  for oldgroup,newgroup in zip(state_dict['param_groups'],self.param_groups):
   for oldid,p in zip(oldgroup['params'],newgroup['params']):
    original=state_dict['state'].get(oldid)
    if not original:continue
    for key in ('master','exp_avg','exp_avg_sq'):
     self.state[p][key]=original[key].to(device=p.device,dtype=torch.float32).clone()
    self.state[p]['step']=int(original['step'])
