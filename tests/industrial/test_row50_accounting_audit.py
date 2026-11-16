import pytest
from industrial_agent.row50_accounting_audit import arithmetic
from industrial_agent.spending import SpendingBlocked


def test_usage_cache_and_rounding():
    assert arithmetic({'prompt_tokens':18861,'completion_tokens':2483,'total_tokens':21344,'prompt_cache_hit_tokens':128,'prompt_cache_miss_tokens':18733,'prompt_tokens_details':{'cached_tokens':128}})==57336


@pytest.mark.parametrize('update',[{'total_tokens':1},{'prompt_cache_hit_tokens':1000},{'prompt_cache_miss_tokens':0},{'completion_tokens':-1},{'prompt_tokens_details':{'cached_tokens':1}}])
def test_inconsistent_usage_cannot_be_reconciled(update):
    usage={'prompt_tokens':18861,'completion_tokens':2483,'total_tokens':21344,'prompt_cache_hit_tokens':128,'prompt_cache_miss_tokens':18733,'prompt_tokens_details':{'cached_tokens':128}};usage.update(update)
    with pytest.raises(SpendingBlocked):arithmetic(usage)
