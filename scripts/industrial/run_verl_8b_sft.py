"""8B formal entry guard. No diagnostic checkpoint can activate formal training.

The current candidate deliberately cannot dispatch: 8B optimizer stability,
full-model numerical parity, exact data, budget and base dev are not accepted.
The eventual launcher must bind an accepted concrete configuration and re-run
all checks; this file makes the current state explicit and fail closed.
"""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.training.experiment_8b import load_candidate,require_8b_formal_sft

def main():
 if len(sys.argv)==2 and sys.argv[1]=='--preflight':
  m=load_candidate();print(json.dumps({'base_model':m['base_model'],'status':m['status'],'formal_activation':m['formal_activation'],'scope':'read-only candidate identity, not an authorization'},ensure_ascii=False));return
 if len(sys.argv)!=1:raise SystemExit('usage: run_verl_8b_sft.py [--preflight]')
 require_8b_formal_sft()
 raise SystemExit('8B native formal dispatcher not yet implemented; no training started')
if __name__=='__main__':main()
