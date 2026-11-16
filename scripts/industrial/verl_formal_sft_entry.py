"""Official Verl trainer, with explicit single-rank no-drop data adapter."""
from verl.trainer.sft_trainer import SFTTrainer, main
from industrial_agent.training.verl_data import install

if __name__ == '__main__':
    install(SFTTrainer)
    main()
