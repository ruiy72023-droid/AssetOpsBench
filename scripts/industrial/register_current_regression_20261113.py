"""Keep historical protocol rejection visible and record current functionality."""
import argparse,collections,json,shutil,sys,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'src'))
from local_4b_identity import sha
from industrial_agent import judge_review_protocol,judge_nonfinish_protocol
def main():
 p=argparse.ArgumentParser();p.add_argument('--xml',required=True);p.add_argument('--log',required=True);p.add_argument('--output',required=True);a=p.parse_args();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
 entries=[];counts=collections.Counter()
 allowed={'industrial_agent.judge_review_protocol.EvidenceIntegrityError: protocol/source changed','industrial_agent.judge_review_protocol.EvidenceIntegrityError: protocol or packet changed'}
 for test in ET.parse(a.xml).iter('testcase'):
  failure=test.find('failure');error=test.find('error');skip=test.find('skipped')
  if failure is not None or error is not None:
   item=failure if failure is not None else error;message=item.get('message','')
   historical=(message in allowed and test.get('classname','').startswith('tests.industrial.test_judge_'))
   category='historical_protocol_freeze_rejection' if historical else 'unresolved_functional_failure'
   entries.append({'test':test.get('classname')+'::'+test.get('name'),'category':category,'message':message});counts[category]+=1
  elif skip is not None:counts['skipped']+=1
  else:counts['passed']+=1
 old=ROOT/'artifacts/industrial/judge_protocol_v2_20261109/release_v2/row_66/packet.json';packet=json.loads(old.read_text());before=sha(old)
 try:judge_review_protocol.validate_packet(packet)
 except judge_review_protocol.EvidenceIntegrityError:rejected=True
 else:rejected=False
 assert rejected and sha(old)==before
 for src,name in [(a.xml,'regression.xml'),(a.log,'regression.log')]:shutil.copyfile(src,out/name)
 frozen={str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'src/industrial_agent').rglob('*.py'))}
 frozen['data/industrial/native_failure_catalog_20261113.json']=sha(ROOT/'data/industrial/native_failure_catalog_20261113.json')
 report={'status':'passed_current_functionality_with_preserved_historical_protocol_rejections' if not counts['unresolved_functional_failure'] else 'failed_current_functionality','full_pytest_suite_green':False,'counts':dict(counts),'failures':entries,'current_finish_protocol_descriptor':judge_review_protocol.descriptor(),'current_nonfinish_protocol_descriptor':judge_nonfinish_protocol.descriptor(),'old_protocol_packet':{'path':str(old),'sha256':before,'still_rejected_by_current_source':rejected,'rewritten':False},'frozen_source_files':frozen,'validation_logs':{'regression.xml':sha(out/'regression.xml'),'regression.log':sha(out/'regression.log')},'scope':'Local functionality and immutable protocol identity checks; no paid Judge calls or remote semantic acceptance. Historical frozen campaigns cannot be resumed under current runtime.'}
 (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'status':report['status'],'counts':report['counts']}))
if __name__=='__main__':main()
