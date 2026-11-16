import torch,json
from pathlib import Path
root=Path('/opt/industrial-training')
a=root/'verl_tail_diagnostic_20261109/checkpoints/global_step_2'
b=root/'verl_tail_resume_20261109/checkpoints/global_step_2'

def leaves(value,prefix=''):
 if torch.is_tensor(value):
  if hasattr(value,'to_local'):value=value.to_local()
  yield prefix,value
 elif isinstance(value,dict):
  for k,v in value.items():yield from leaves(v,prefix+'/'+str(k))
 elif isinstance(value,(list,tuple)):
  for i,v in enumerate(value):yield from leaves(v,prefix+'/'+str(i))

report={}
for name in ['model_world_size_1_rank_0.pt','optim_world_size_1_rank_0.pt']:
 x=torch.load(a/name,map_location='cpu',weights_only=False);y=torch.load(b/name,map_location='cpu',weights_only=False)
 xx=dict(leaves(x));yy=dict(leaves(y));bad=[]
 for k,t in xx.items():
  u=yy[k]
  if not torch.equal(t,u):bad.append({'key':k,'max_abs':(t-u).abs().max().item()})
 report[name]={'tensor_count':len(xx),'keys_equal':xx.keys()==yy.keys(),'mismatch':bad}
 del x,y,xx,yy
Path('/opt/data/private/AssetOpsBench/artifacts/industrial/verl_single_route_20261109/tail_tensor_comparison.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
