"""Diagnostic-only official Verl trainer, never a formal-training bypass."""
import os,torch
if 'PARITY_CAPTURE_DIR' not in os.environ:raise ValueError('explicit diagnostic capture directory required')
torch.manual_seed(73);torch.cuda.manual_seed_all(73);torch.use_deterministic_algorithms(True)
if os.environ.get('PARITY_FP32_REDUCTION')=='1':
 torch.backends.cuda.matmul.allow_bf16_reduced_precision_reduction=False
 torch.backends.cuda.matmul.allow_tf32=False
from verl.trainer.sft_trainer import main,SFTTrainer
if os.environ.get('PARITY_NO_DROP')=='1':
 from industrial_agent.training.verl_data import install
 install(SFTTrainer)
if __name__=='__main__':main()
