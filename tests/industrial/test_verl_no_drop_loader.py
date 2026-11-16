"""Odd real dataset cardinality and exact loader continuation, independent of model loss."""
import pytest
pytest.importorskip("torch")
pytest.importorskip("torchdata")
from industrial_agent.training.verl_data import no_drop_loader


def test_all_rows_once_and_epoch_shuffle():
    sampler, loader = no_drop_loader(list(range(1257)), 2, list, num_workers=0)
    first = [i for batch in loader for i in batch]
    assert len(loader) == 629
    assert len(first) == len(set(first)) == 1257
    assert sorted(first) == list(range(1257))
    sampler.set_epoch(1)
    second = [i for batch in loader for i in batch]
    assert sorted(second) == sorted(first) and first != second


def test_resume_before_odd_tail_keeps_exact_order():
    _, loader = no_drop_loader(list(range(1257)), 2, list, num_workers=0)
    iterator = iter(loader)
    prefix = [i for _ in range(627) for i in next(iterator)]
    state = loader.state_dict()
    expected = list(iterator)
    _, resumed = no_drop_loader(list(range(1257)), 2, list, num_workers=0)
    resumed.load_state_dict(state)
    actual = list(resumed)
    assert actual == expected and [len(b) for b in actual] == [2, 1]
    assert len(set(prefix + [i for batch in actual for i in batch])) == 1257
