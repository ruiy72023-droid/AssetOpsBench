"""Diagnostic-only: PEFT casts adapters to BF16 for FSDP uniformity."""
import torch
import industrial_agent.training.verl_sft_compat
from verl.workers.engine.fsdp.transformer_impl import FSDPEngine
_original=FSDPEngine._build_lora_module
def _bf16_lora(self,module):
    result=_original(self,module)
    result.to(dtype=torch.bfloat16)
    assert all(p.dtype==torch.bfloat16 for p in result.parameters())
    print("diagnostic BF16 base and LoRA parameters unified",flush=True)
    return result
FSDPEngine._build_lora_module=_bf16_lora

# Diagnostic-only SP fused SFT metadata and exact global shifted labels.
from verl.workers.engine.fsdp.transformer_impl import FSDPEngineWithLMHead
from verl.utils import tensordict_utils as tu
_orig_inputs=FSDPEngineWithLMHead.prepare_model_inputs
def _sp_inputs(self,micro_batch):
    if self.use_ulysses_sp and self.use_remove_padding and self.model_config.use_fused_kernels and 'loss_mask' in micro_batch.keys():
        tu.assign_non_tensor(micro_batch,use_fused_kernels=True)
        args,extra=_orig_inputs(self,micro_batch)
        # Fused forward rolls labels left internally. Undo that locally so the
        # engine's already globally shifted, SP-sliced labels are preserved.
        shifted=extra['input_ids_rmpad_rolled']
        args['labels']=torch.roll(shifted,shifts=1,dims=0).unsqueeze(0)
        return args,extra
    return _orig_inputs(self,micro_batch)
FSDPEngineWithLMHead.prepare_model_inputs=_sp_inputs
