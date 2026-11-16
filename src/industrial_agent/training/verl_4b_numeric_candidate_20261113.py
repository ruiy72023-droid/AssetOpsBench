"""Unaccepted 4B candidate: FP32 GEMM accumulation, original BF16 LoRA/AdamW.

Kept separate from the historical integration so its original hashes and
49K evidence remain valid for their original numerical configuration.
"""
import torch

torch.backends.cuda.matmul.allow_bf16_reduced_precision_reduction = False
torch.backends.cuda.matmul.allow_tf32 = False

import industrial_agent.training.verl_4b_sp_candidate  # noqa: E402,F401
