"""Explicit integration fixes for pinned Verl v0.6.1 fused SFT.

Loaded through HFModelConfig.external_lib. Keep upstream files, fused kernel,
SFT loss, optimizer and checkpoint implementation unchanged. The pinned SFT
trainer omits fused metadata; its padded fused output branch is PPO-shaped.
Only fused no-padding SFT batches (loss_mask present) use this adapter.
"""
import torch
from verl.workers.engine.fsdp.transformer_impl import FSDPEngineWithLMHead


def fused_sft_outputs(output, micro_batch):
    ids=micro_batch['input_ids']
    lengths=ids.offsets().diff()
    if output.log_probs.shape[0]!=ids.shape[0] or output.log_probs.shape[1]!=int(lengths.max()):
        raise ValueError('fused SFT output must cover every original token')
    # Preserve all original positions, excluding only explicit batch padding.
    # The native sft_loss rolls the original action-only mask by one position.
    starts=torch.zeros_like(lengths)
    nested=torch.nested.narrow(output.log_probs,1,starts,lengths,layout=torch.jagged)
    flat=torch.cat(list(nested.unbind()))
    return {'log_probs':torch.nested.nested_tensor_from_jagged(flat,ids.offsets())}


def install():
    cls=FSDPEngineWithLMHead
    if getattr(cls,'_industrial_fused_sft_compat',False):return
    original_inputs=cls.prepare_model_inputs
    original_outputs=cls.prepare_model_outputs
    def enabled(self,batch):
        return (self.model_config.use_fused_kernels and not self.use_remove_padding
                and 'loss_mask' in batch.keys() and 'old_log_probs' not in batch.keys())
    def inputs(self,micro_batch):
        result,extra=original_inputs(self,micro_batch)
        if enabled(self,micro_batch):
            result.update(return_dict=True,temperature=micro_batch['temperature'])
        return result,extra
    def outputs(self,output,output_args,micro_batch):
        if enabled(self,micro_batch):return fused_sft_outputs(output,micro_batch)
        return original_outputs(self,output,output_args,micro_batch)
    cls.prepare_model_inputs=inputs
    cls.prepare_model_outputs=outputs
    cls._industrial_fused_sft_compat=True
    print('industrial explicit Verl v0.6.1 fused SFT compatibility enabled',flush=True)


install()
