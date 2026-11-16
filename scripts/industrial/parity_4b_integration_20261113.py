"""Actual final SP2 integration, plus an SP1 reference metadata adapter only."""
import os
from pathlib import Path
import torch
import industrial_agent.training.verl_4b_sp_candidate
from verl.workers.engine.fsdp.transformer_impl import FSDPEngineWithLMHead
from verl.utils import tensordict_utils as tu
_original=FSDPEngineWithLMHead.prepare_model_inputs
def inputs(self,micro_batch):
 batch=micro_batch
 if not self.use_ulysses_sp and self.use_remove_padding and self.model_config.use_fused_kernels and 'loss_mask' in batch.keys():
  tu.assign_non_tensor(batch,use_fused_kernels=True);args,extra=_original(self,batch);args['labels']=torch.roll(extra['input_ids_rmpad_rolled'],1,dims=0).unsqueeze(0);return args,extra
 return _original(self,batch)
FSDPEngineWithLMHead.prepare_model_inputs=inputs

_original_outputs=FSDPEngineWithLMHead.prepare_model_outputs
def outputs(self,output,output_args,micro_batch):
 result=_original_outputs(self,output,output_args,micro_batch)
 self._parity_forward_count=getattr(self,'_parity_forward_count',0)+1
 def flat(value):return value.values().detach().cpu().clone() if value.is_nested else value.detach().cpu().clone()
 path=Path(os.environ['PARITY_CAPTURE_DIR']);path.mkdir(parents=True,exist_ok=True)
 torch.save({'input_ids':flat(micro_batch['input_ids']),'loss_mask':flat(micro_batch['loss_mask']),
             'position_ids':flat(micro_batch['position_ids']),'offsets':micro_batch['input_ids'].offsets().cpu(),
             'log_probs':flat(result['log_probs']),
             'shifted_labels':output_args['input_ids_rmpad_rolled'].detach().cpu()},
            path/f'forward{self._parity_forward_count}_rank{os.environ["RANK"]}.pt')
 return result
FSDPEngineWithLMHead.prepare_model_outputs=outputs
