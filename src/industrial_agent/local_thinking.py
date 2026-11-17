"""Separate Qwen reasoning tokens from final content without losing accounting."""
def thinking_mode(data):
    value = data.get('enable_thinking', False)
    if type(value) is not bool:
        raise ValueError('enable_thinking must be boolean')
    if value and data.get('return_action_logprobs'):
        raise ValueError('thinking action logprobs/mask not validated')
    return value


def split_generation(tokenizer, generated, enabled):
    if not enabled:
        return {'content': tokenizer.decode(generated, skip_special_tokens=True)}
    closing = tokenizer.convert_tokens_to_ids('</think>')
    if closing is None or closing == tokenizer.unk_token_id:
        raise ValueError('Qwen thinking delimiter unavailable')
    if closing not in generated:
        return {'content': '', 'reasoning_content': tokenizer.decode(generated, skip_special_tokens=True),
                'reasoning_complete': False}
    index = generated.index(closing)
    return {'content': tokenizer.decode(generated[index+1:], skip_special_tokens=True).strip(),
            'reasoning_content': tokenizer.decode(generated[:index], skip_special_tokens=True),
            'reasoning_complete': True}
