import hashlib,json
import pytest
from industrial_agent.training import experiment_8b as m

def write_pointer(tmp_path,manifest):
 f=tmp_path/'manifest.json';f.write_text(json.dumps(manifest));p=tmp_path/'pointer.json';p.write_text(json.dumps({'manifest':'manifest.json','sha256':hashlib.sha256(f.read_bytes()).hexdigest()}));return p

def test_unaccepted_candidate_never_activates(tmp_path):
 p=write_pointer(tmp_path,{'base_model':'Qwen3-8B','active_routes':['verl'],'status':'candidate','formal_activation':False,'frozen_files':{}})
 with pytest.raises(ValueError,match='not activated'):m.require_8b_formal_sft(p,root=tmp_path)

def test_accepted_flag_alone_cannot_bypass_data_and_evidence(tmp_path):
 data=tmp_path/'data.jsonl';data.write_text('sample\n');digest=hashlib.sha256(data.read_bytes()).hexdigest();card=tmp_path/'card.json';card.write_text(json.dumps({'status':'accepted_for_sft','contract':'state_bound_v1','data_sha256':digest}));p=write_pointer(tmp_path,{'base_model':'Qwen3-8B','active_routes':['verl'],'status':'accepted_for_formal_sft','formal_activation':True,'frozen_files':{},'training_data':'data.jsonl','data_card':'card.json','data_sha256':digest,'evidence':{}})
 with pytest.raises(ValueError,match='missing distributed_full_model_gradient_parity'):m.require_8b_formal_sft(p,root=tmp_path)

def test_tampered_manifest_or_source_fails(tmp_path):
 f=tmp_path/'source.py';f.write_text('old');mfest={'base_model':'Qwen3-8B','active_routes':['verl'],'status':'candidate','formal_activation':False,'frozen_files':{'source.py':hashlib.sha256(f.read_bytes()).hexdigest()}};p=write_pointer(tmp_path,mfest);f.write_text('new')
 with pytest.raises(ValueError,match='frozen file changed'):m.load_candidate(p,root=tmp_path)
