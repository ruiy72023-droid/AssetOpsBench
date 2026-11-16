"""Candidate-only 8B gate; original 1.7B experiment identity remains untouched.

An 8B diagnostic checkpoint is not a formal SFT authorization.  A subsequent
immutable accepted manifest must bind every numerical, data and runtime proof.
"""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
CANDIDATE=ROOT/'configs/industrial/verl_8b_candidate_experiment.json'
REQUIRED=('distributed_full_model_gradient_parity','bf16_optimizer_stability','checkpoint_resume_equivalence','capacity_49k','data_semantic_coverage','data_token_mask','whole_task_budget','same_protocol_base_dev')
def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as stream:
  for part in iter(lambda:stream.read(8*1024*1024),b''):h.update(part)
 return h.hexdigest()
def _under_root(root,name):
 p=(root/name).resolve()
 if not p.is_relative_to(root.resolve()):raise ValueError('8B experiment path escapes repository')
 return p
def load_candidate(pointer_path=None,*,root=None):
 root=Path(root or ROOT).resolve();pointer=json.loads(Path(pointer_path or CANDIDATE).read_text());target=_under_root(root,pointer['manifest'])
 if sha(target)!=pointer['sha256']:raise ValueError('8B candidate manifest identity changed')
 m=json.loads(target.read_text())
 if m.get('base_model')!='Qwen3-8B' or m.get('active_routes')!=['verl']:raise ValueError('invalid 8B candidate model or route')
 for name,digest in m.get('frozen_files',{}).items():
  if sha(_under_root(root,name))!=digest:raise ValueError('8B candidate frozen file changed: '+name)
 return m
def require_8b_formal_sft(pointer_path=None,*,root=None):
 root=Path(root or ROOT).resolve();m=load_candidate(pointer_path,root=root)
 if m.get('status')!='accepted_for_formal_sft' or m.get('formal_activation') is not True:raise ValueError('8B formal SFT blocked: candidate not activated and accepted')
 data=_under_root(root,m['training_data']);card=_under_root(root,m['data_card']);d=json.loads(card.read_text())
 if sha(data)!=m['data_sha256'] or d.get('data_sha256')!=m['data_sha256'] or d.get('status')!='accepted_for_sft' or d.get('contract')!='state_bound_v1':raise ValueError('8B formal SFT blocked: exact data or contract not accepted')
 for name in REQUIRED:
  proof=m.get('evidence',{}).get(name,{})
  if proof.get('passed') is not True or not proof.get('path') or not proof.get('sha256'):raise ValueError('8B formal SFT blocked: missing '+name)
  path=_under_root(root,proof['path'])
  if not path.is_file() or sha(path)!=proof['sha256']:raise ValueError('8B formal SFT blocked: evidence changed '+name)
 return m
