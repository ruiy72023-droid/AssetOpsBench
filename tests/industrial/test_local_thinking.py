import pytest
from industrial_agent.local_thinking import thinking_mode, split_generation

class Tokenizer:
    unk_token_id = -1
    def convert_tokens_to_ids(self, value): return 9
    def decode(self, ids, **kw): return ''.join({1:'reason',2:'{"action":"finish"}',9:''}[i] for i in ids)

def test_reasoning_never_becomes_executable_content_when_cut_off():
    value = split_generation(Tokenizer(), [1], True)
    assert value['content'] == '' and value['reasoning_complete'] is False

def test_final_is_separate_and_raw_ids_remain_untouched():
    ids = [1,9,2]
    value = split_generation(Tokenizer(), ids, True)
    assert value['content'] == '{"action":"finish"}' and value['reasoning_content'] == 'reason'
    assert ids == [1,9,2]

def test_default_and_plain_mode_preserve_existing_interface():
    assert thinking_mode({}) is False
    assert split_generation(Tokenizer(), [2], False) == {'content':'{"action":"finish"}'}

@pytest.mark.parametrize('value', [1, 'true', None])
def test_bad_mode_rejected(value):
    with pytest.raises(ValueError): thinking_mode({'enable_thinking':value})

def test_unvalidated_training_mask_rejected_before_generation():
    with pytest.raises(ValueError): thinking_mode({'enable_thinking':True,'return_action_logprobs':True})
