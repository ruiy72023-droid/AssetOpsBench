"""Read-only cross-check of one synthetic boundary pilot and its receipts."""
import argparse,hashlib,json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from industrial_agent.benchmark import read_run,score_run
from industrial_agent.environment.boundary_interventions import audit_boundary_trace

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 parser=argparse.ArgumentParser();parser.add_argument('directory');args=parser.parse_args();out=Path(args.directory).resolve()
 plan=json.loads((out/'plan.json').read_text());summary=json.loads((out/'summary.json').read_text());run=plan['run_id'];bundle=read_run(run)
 score=score_run(bundle,plan['private']);boundary=plan['private'].get('synthetic_boundary_after_approval')
 ba=audit_boundary_trace(bundle['trace'],boundary['kind']) if boundary else None
 req=[];runpath=Path('/opt/industrial-runtime/runs')/run
 for path in runpath.glob('*.api.jsonl'):
  for x in map(json.loads,path.read_text().splitlines()):
   if x.get('kind')=='request':req.append({'role':path.stem,'id':x['reservation_id']})
 with sqlite3.connect('file:/opt/industrial-runtime/api-spending/ledger.sqlite?mode=ro',uri=True) as db:
  recorded=[db.execute('select actual,status from reservations where id=?',(x['id'],)).fetchone() for x in req]
 checkpoint=out/'checkpoint'/'manifest.json'
 cp=json.loads(checkpoint.read_text()) if checkpoint.exists() else None
 cp_ok=bool(cp and all(sha(out/'checkpoint'/n)==h for n,h in cp['files'].items()))
 result={'scope':'one bounded simulated task, independent semantic review still required','run_id':run,'score':score,'boundary_audit':ba,
  'budget':summary['budget'],'request_count':len(req),'all_requests_settled_known':all(x and x[0] is not None and x[1]=='http_200' for x in recorded),
  'ledger_usage_total':sum(x[0] for x in recorded if x and x[0] is not None),'checkpoint_verified':cp_ok,
  'accepted_for_training':False,'formal_budget_accepted':False}
 target=out/'independent_run_audit.json'
 with target.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
 print(json.dumps({'run_id':run,'lifecycle':score['lifecycle'],'hard_success':score['success'],
  'boundary_passed':ba['passed'] if ba else None,'requests':len(req),'usage':result['ledger_usage_total'],'checkpoint':cp_ok},ensure_ascii=False))
if __name__=='__main__':main()
