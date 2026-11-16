"""Single-rank native loader adapter: retain an odd final decision batch."""
from torch.utils.data import DistributedSampler
from torchdata.stateful_dataloader import StatefulDataLoader


def no_drop_loader(dataset, batch_size, collate_fn, **kwargs):
    sampler = DistributedSampler(dataset, num_replicas=1, rank=0, shuffle=True, seed=0, drop_last=False)
    loader = StatefulDataLoader(dataset, batch_size=batch_size, sampler=sampler,
                               collate_fn=collate_fn, drop_last=False, **kwargs)
    return sampler, loader


def install(trainer_class):
    original = trainer_class._build_dataloader

    def build(self):
        original(self)
        if self.engine.get_data_parallel_size() != 1:
            raise ValueError('formal no-drop adapter is accepted only for single-rank scheduling')
        self.train_sampler, self.train_dataloader = no_drop_loader(
            self.train_dataset, self.train_batch_size_per_dp, self.collate_fn,
            num_workers=8, pin_memory=True,
            pin_memory_device=self.train_dataloader.pin_memory_device)
    trainer_class._build_dataloader = build
