"""Native diagnostic entry, guarded by its frozen plan; never a formal entry."""
import hashlib,json,os
from pathlib import Path
import torch

plan_path=Path(os.environ['INDUSTRIAL_4B_NUMERIC_DIAGNOSTIC_PLAN'])
assert hashlib.sha256(plan_path.read_bytes()).hexdigest()==os.environ['INDUSTRIAL_4B_NUMERIC_DIAGNOSTIC_PLAN_SHA']
plan=json.loads(plan_path.read_text());assert plan['formal_training'] is False
for name,h in plan['source_sha256'].items():assert hashlib.sha256(Path(name).read_bytes()).hexdigest()==h,name
torch.use_deterministic_algorithms(True)
import industrial_agent.training.verl_4b_numeric_candidate_20261113
from verl.trainer.sft_trainer import main,SFTTrainer
from industrial_agent.training.verl_data import install
install(SFTTrainer)
if __name__=='__main__':
    try:main()
    finally:
        print(json.dumps({'kind':'numeric_diagnostic_device','rank':os.environ['RANK'],
                          'peak_allocated_bytes':torch.cuda.max_memory_allocated(),
                          'bf16_reduced_precision_reduction':torch.backends.cuda.matmul.allow_bf16_reduced_precision_reduction,
                          'tf32':torch.backends.cuda.matmul.allow_tf32}),flush=True)
