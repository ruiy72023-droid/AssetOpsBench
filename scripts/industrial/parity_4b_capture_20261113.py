"""Observe actual formal optimizer inputs/outputs without changing the update."""
import os
from pathlib import Path
import torch
from industrial_agent.training.fp32_master_adamw_candidate import FP32MasterAdamW
class CaptureAdamW(FP32MasterAdamW):
 def step(self,closure=None):
  entries=[]
  def local(value):return (value.to_local() if hasattr(value,'to_local') else value).detach().float().cpu().clone()
  for group in self.param_groups:
   for i,p in enumerate(group['params']):
    if p.grad is not None:entries.append({'index':i,'shape':tuple(p.shape),'placement':[str(x) for x in getattr(p,'placements',[])],'initial':local(p),'gradient':local(p.grad)})
  result=super().step(closure)
  for entry,p in zip(entries,[p for group in self.param_groups for p in group['params'] if p.grad is not None]):
   entry['updated']=local(p)
   for key in ['master','exp_avg','exp_avg_sq']:entry[key]=local(self.state[p][key])
  self._capture_step=getattr(self,'_capture_step',0)+1
  out=Path(os.environ['PARITY_CAPTURE_DIR']);out.mkdir(parents=True,exist_ok=True);torch.save(entries,out/f'step{self._capture_step}_rank{os.environ["RANK"]}.pt')
  return result
