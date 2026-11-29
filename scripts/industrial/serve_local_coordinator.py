"""Loopback-only, serial Transformers inference. No remote fallback or training."""
import argparse
from contextlib import contextmanager, nullcontext
from copy import copy
import hashlib
import json
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
import resource
import time
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
from industrial_agent.training.provenance import policy_version
from industrial_agent.local_thinking import thinking_mode, split_generation
from industrial_agent.local_sampling import generation_options, VERSION as SAMPLING_VERSION
from industrial_agent.system_agents.native_tools import parse_tool_message


class RequestRoPE:
    def __init__(self, config, rotary, profile):
        self.rotary = rotary
        self.original_context = profile['rope_policy']['original_context']
        if (rotary.rope_type != 'default'
                or not 0 < self.original_context < profile['context']
                or profile['context'] > config.max_position_embeddings):
            raise ValueError('request-length YaRN requires original RoPE and a bounded window')
        self.config = copy(config)
        self.config.max_position_embeddings = self.original_context

    def describe(self, prompt_tokens, output_limit):
        length = prompt_tokens + output_limit
        factor = max(1.0, length / self.original_context)
        return {'type': 'yarn' if factor > 1.0 else 'default', 'factor': factor,
                'original_context': self.original_context, 'reserved_sequence_length': length}

    @contextmanager
    def apply(self, rope):
        if rope['type'] == 'default':
            yield
            return
        from transformers.modeling_rope_utils import ROPE_INIT_FUNCTIONS

        rotary = self.rotary
        inv_freq, attention_scaling = rotary.inv_freq, rotary.attention_scaling
        self.config.rope_scaling = {'rope_type': 'yarn', 'factor': rope['factor']}
        computed = ROPE_INIT_FUNCTIONS['yarn'](self.config, inv_freq.device)
        # The serial server holds one basis from prefill through KV-cache decoding.
        rotary.inv_freq, rotary.attention_scaling = computed
        try:
            yield
        finally:
            rotary.inv_freq, rotary.attention_scaling = inv_freq, attention_scaling


def main():
    p=argparse.ArgumentParser();p.add_argument('--model',default='/opt/industrial-models/Qwen3-1.7B');p.add_argument('--adapter');p.add_argument('--adapter-selection',type=Path);p.add_argument('--port',type=int,default=18081);p.add_argument('--context',type=int,default=16384);p.add_argument('--audit',required=True);p.add_argument('--context-profile');p.add_argument('--attention',choices=['sdpa','flash_attention_2'],default='sdpa');args=p.parse_args()
    import torch
    from transformers import AutoConfig,AutoModelForCausalLM,AutoTokenizer
    torch.set_num_threads(4);torch.manual_seed(73)
    audit=Path(args.audit);audit.parent.mkdir(parents=True,exist_ok=True)
    def event(**value):
        with audit.open('a') as f:f.write(json.dumps({'time':time.time(),'rss_max_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'peak_vram_bytes':torch.cuda.max_memory_allocated(),**value},ensure_ascii=False)+'\n')
    is_4b=Path(args.model).resolve()==Path('/opt/data/private/industrial-models/Qwen3-4B').resolve()
    is_8b=Path(args.model).resolve()==Path('/opt/data/private/Qwen3-8B/b968826d9c46dd6066d109eabc6255188de91218').resolve()
    revision='70d244cc86ccca08cf5af4e1e306ecf908b1ad5e';verified_files=None
    selected = None
    if args.adapter_selection is not None and (not is_8b or not args.adapter):
        raise ValueError('the coordinator selection is for an explicit 8B adapter')
    if is_4b:
        from local_4b_identity import verify,version as version_4b,REVISION
        verified_files=verify(args.model);revision=REVISION
        if args.attention!='flash_attention_2' or not args.context_profile:raise ValueError('4B requires explicit FlashAttention and validated context profile')
    elif is_8b:
        from local_8b_identity import verify as verify_8b,version as version_8b,REVISION as REVISION_8B
        if args.adapter:
            from local_8b_sft_identity import selected_policy
            if args.adapter_selection is None:
                raise ValueError('8B adapter requires its completed formal selection directory')
            selected = selected_policy(args.adapter_selection)
            if Path(args.adapter).resolve() != Path(selected['adapter_path']):
                raise ValueError('loaded 8B adapter differs from the selected coordinator')
        verified_files=verify_8b(args.model);revision=REVISION_8B
        if args.attention!='flash_attention_2' or not args.context_profile:raise ValueError('8B requires explicit FlashAttention and context profile')
    elif Path(args.model).resolve()!=Path('/opt/industrial-models/Qwen3-1.7B').resolve():raise ValueError('unsupported unverified model path')
    model_id=('Qwen3-4B' if is_4b else 'Qwen3-8B' if is_8b else 'Qwen3-1.7B')+(':'+Path(args.adapter).name if args.adapter else ':base')
    if selected is not None:
        model_id = selected['model']
    tokenizer=AutoTokenizer.from_pretrained(args.model,local_files_only=True)
    config=AutoConfig.from_pretrained(args.model,local_files_only=True)
    profile_bytes=Path(args.context_profile).read_bytes() if args.context_profile else None
    profile=json.loads(profile_bytes) if profile_bytes else None
    profile_hash=hashlib.sha256(profile_bytes).hexdigest() if profile_bytes else None
    if profile:
        if args.context!=profile['context']:raise ValueError('context profile mismatch')
        if (is_4b or is_8b) and (profile.get('base_revision')!=revision or profile.get('base_model')!='Qwen/'+model_id.split(':')[0]):raise ValueError('4B profile identity mismatch')
        for key,value in profile['model_overrides'].items():setattr(config,key,value)
    if args.context>config.max_position_embeddings:raise ValueError('context exceeds explicit position configuration')
    model=AutoModelForCausalLM.from_pretrained(args.model,config=config,torch_dtype=torch.bfloat16,attn_implementation=args.attention,local_files_only=True,**({'device_map':'balanced'} if is_8b else {}))
    if not is_8b:model=model.to('cuda')
    if args.adapter:
        from peft import PeftModel
        if is_4b:
            adapter_config=json.loads((Path(args.adapter)/'adapter_config.json').read_text())
            if (adapter_config.get('r')!=8 or adapter_config.get('lora_alpha')!=16
                or set(adapter_config.get('target_modules',[]))!={'q_proj','v_proj'}
                or adapter_config.get('revision')!=revision
                or adapter_config.get('base_model_name_or_path')!=args.model):
                raise ValueError('4B adapter differs from the validated rank8/alpha16 q/v profile')
        model=PeftModel.from_pretrained(model,args.adapter,is_trainable=False,**({'autocast_adapter_dtype':False} if is_4b or is_8b else {}))
    if (is_4b or is_8b) and any(p.dtype!=torch.bfloat16 for p in model.parameters()):
        raise ValueError('4B inference requires BF16 base and adapter parameters')
    model.eval();version=version_4b(args.adapter) if is_4b else version_8b() if is_8b else policy_version(args.adapter)
    if selected is not None:
        version = selected['policy_version']
    rope_policy = (profile or {}).get('rope_policy')
    if rope_policy and (rope_policy['type'] != 'request_length_yarn' or not is_8b):
        raise ValueError('unsupported request-level RoPE policy')
    rope_model = model.get_base_model() if selected is not None else model
    request_rope = RequestRoPE(config, rope_model.model.rotary_emb, profile) if rope_policy else None
    event(kind='loaded',model=model_id,revision=revision,adapter=args.adapter,context=args.context,enable_thinking=False,context_profile=profile,context_profile_sha256=profile_hash,verified_files=verified_files,attention=args.attention,selected_coordinator=selected)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def send_json(self,status,value):
            data=json.dumps(value,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if self.path=='/health':return self.send_json(200,{'ready':True,'model':model_id,'context':args.context,'revision':revision,'policy_version':version,'context_profile':profile,'context_profile_sha256':profile_hash,'attention':args.attention,'thinking_request_option_supported':True,'sampling_version':SAMPLING_VERSION,'native_tool_calling_supported':True,'token_count_preflight_supported':True})
            self.send_json(404,{'error':'not_found'})
        def do_POST(self):
            try:
                if self.path not in {'/v1/chat/completions','/v1/tokenize'}:return self.send_json(404,{'error':'not_found'})
                size=int(self.headers['Content-Length'])
                if size>4_000_000:raise ValueError('request_too_large')
                data=json.loads(self.rfile.read(size))
                if data['model']!=model_id or data.get('stream'):raise ValueError('unsupported_model_or_stream')
                if data.get('tool_choice','auto')!='auto':raise ValueError('only_native_automatic_tool_selection_supported')
                enabled=thinking_mode(data)
                effective_sampling=generation_options(data)
                limit=int(data.get('max_tokens',1024))
                if not 1<=limit<=8192:raise ValueError('invalid_output_limit')
                tokens=tokenizer.apply_chat_template(data['messages'],tools=data.get('tools') or None,tokenize=True,add_generation_prompt=True,enable_thinking=enabled,return_tensors='pt',return_dict=False)
                rope = request_rope.describe(tokens.shape[-1], limit) if request_rope else None
                if self.path=='/v1/tokenize':return self.send_json(200,{'prompt_tokens':tokens.shape[-1],'context':args.context,'model':model_id,'template_source':'loaded_model_tokenizer','rope':rope})
                if tokens.shape[-1]+limit>args.context:raise ValueError('context_overflow_no_truncation')
                tokens=tokens.to(model.get_input_embeddings().weight.device)
                temp=float(data.get('temperature',0));top_p=float(data.get('top_p',1))
                seed=data.get('seed')
                if seed is not None:torch.manual_seed(int(seed))
                start=time.monotonic()
                with torch.inference_mode(), request_rope.apply(rope) if request_rope else nullcontext():
                    out=model.generate(tokens,max_new_tokens=limit,**effective_sampling,pad_token_id=tokenizer.pad_token_id,eos_token_id=tokenizer.eos_token_id)
                generated=out[0,tokens.shape[-1]:].tolist();message=split_generation(tokenizer,generated,enabled)
                end=generated[-1] if generated else None
                eos=model.generation_config.eos_token_id
                eos=[eos] if isinstance(eos,int) else eos
                finish='stop' if end in eos else 'length'
                if finish=='stop' and data.get('tools'):
                    try:
                        message=parse_tool_message(message)
                        if message.get('tool_calls'):finish='tool_calls'
                    except (ValueError,TypeError) as error:
                        event(kind='native_tool_parse_rejected',error=str(error),generated_ids=generated)
                usage={'prompt_tokens':tokens.shape[-1],'completion_tokens':len(generated),'total_tokens':out.shape[-1]}
                event(kind='generation',model=model_id,usage=usage,seconds=time.monotonic()-start,finish_reason=finish,temperature=temp,seed=seed,enable_thinking=enabled,effective_sampling=effective_sampling,sampling_version=SAMPLING_VERSION,rope=rope)
                provenance={'policy_version':version,'input_ids':tokens[0].tolist(),'action_ids':generated,'enable_thinking':enabled,'generated_ids_include_reasoning':enabled,'effective_sampling':effective_sampling,'sampling_version':SAMPLING_VERSION,'seed':seed}
                if data.get('return_action_logprobs'):
                    if temp!=1.0 or top_p!=1.0:raise ValueError('policy_logprobs_require_temperature_one_top_p_one')
                    with torch.inference_mode(), request_rope.apply(rope) if request_rope else nullcontext():
                        logits=model(input_ids=out,logits_to_keep=len(generated)+1).logits[0,:-1].float()
                        labels=torch.tensor(generated,device=logits.device)
                        provenance['old_logps']=torch.log_softmax(logits,dim=-1).gather(-1,labels[:,None]).squeeze(-1).cpu().tolist()
                    provenance['mask']=[1]*len(generated)
                self.send_json(200,{'model':model_id,'choices':[{'message':{'role':'assistant',**message},'finish_reason':finish}], 'usage':usage,
                    'token_provenance':provenance})
            except Exception as e:
                event(kind='failure',error_kind=type(e).__name__,reason=str(e))
                self.send_json(400,{'error_kind':type(e).__name__,'reason':str(e)})
    print(json.dumps({'ready':True,'model':model_id,'port':args.port}),flush=True)
    HTTPServer(('127.0.0.1',args.port),Handler).serve_forever()

if __name__=='__main__':main()
