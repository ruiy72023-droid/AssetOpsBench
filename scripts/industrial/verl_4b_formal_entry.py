"""Provisional deterministic SP2 native Verl entry; gated by parent launcher."""
import torch
torch.use_deterministic_algorithms(True)
from industrial_agent.training.experiment_4b_formal import require_formal_4b
from verl.trainer.sft_trainer import SFTTrainer, main
from industrial_agent.training.verl_data import install

if __name__ == '__main__':
    require_formal_4b()
    install(SFTTrainer)
    main()
