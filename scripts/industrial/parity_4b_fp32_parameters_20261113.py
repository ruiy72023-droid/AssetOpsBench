"""Diagnostic hypothesis: keep parameter/gradient storage FP32, compute BF16."""
import torch
import parity_4b_integration_20261113
import industrial_agent.training.verl_4b_sp_candidate as existing
from verl.workers.engine.fsdp.transformer_impl import FSDPEngine
def fp32_lora(self,module):
 result=existing._original(self,module)
 result.to(dtype=torch.float32)
 assert all(p.dtype==torch.float32 for p in result.parameters())
 print('diagnostic FP32 parameter/gradient storage with native BF16 mixed precision',flush=True)
 return result
FSDPEngine._build_lora_module=fp32_lora
