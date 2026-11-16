"""Actual default-client validation; no scripted scores or generation API."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.rag.client import RagClient
from industrial_agent.rag.retrieval import Retriever
from industrial_agent.rag.settings import profile


def asset():
    return {'brand':'Daikin','model':'EWWD-VZXS','controller':'MicroTech','revision':'08','cooling_type':'water_cooled',
        'options':{k:True for k in ['flexible_current_limit','demand_limit','setpoint_reset','energy_meter','rapid_recovery_module','leak_detector','oil_level_switch','high_temperature_application']},
        'configuration':{'external_fault_input_mode':'event','application_mode':'heat'}}


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);args=p.parse_args();out=Path(args.output)
    if out.exists():raise ValueError('immutable validation exists')
    out.parent.mkdir(parents=True,exist_ok=True)
    client=RagClient(device='cuda:0',log_path=str(out.with_suffix('.worker.log')))
    rows=[]
    try:
        active,_=profile();assert client.metadata['corpus_hash']==active['corpus_sha256']
        positives=[('泵启动后水流开关始终不闭合，2号冷凝器泵报警要查什么','6.1.5'),
            ('控制器报EnergyMtrCommFail，如何检查Modbus','6.1.6'),
            ('进水与出水测温接线接反，如何核查蒸发器温度倒置','6.2.4'),
            ('冷凝水低温保护触发后哪些水温测量和流量检查要做','6.3.1'),
            ('气体泄漏报警能否因为6.4节说明自动恢复','6.3.8'),
            ('模块无电且快速恢复通信中断，文档如何检查LED及连接器','6.1.10'),
            ('油分离器低油位报警的开关和油量检查','6.5.3'),
            ('机组因急停停机，解除按钮之前必须确认什么','6.3.3')]
        for query,expected in positives:
            r=client.search(asset(),query,top_k=5)
            row={'kind':'additional_positive','query':query,'expected':expected,'status':r['status'],
                'sections':[c['section'] for c in r['evidence']],'passed':any(c['section']==expected for c in r['evidence'])}
            rows.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
        for query in ['如何做西红柿炒鸡蛋','冷水机组控制器WiFi密码是什么','泵电机接线端子紧固扭矩具体多少牛米','油压传感器的出厂校验证书编号','本机组今年的保修到期日是哪天','压缩机内部轴承型号与制造厂家']:
            r=client.search(asset(),query,top_k=5)
            row={'kind':'additional_no_answer','query':query,'status':r['status'],'sections':[c['section'] for c in r['evidence']],
                'passed':r['status']=='INSUFFICIENT_EVIDENCE' and not r['evidence']}
            rows.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
        pump=client.search(asset(),'Condenser Pump #2 Failure',top_k=5)
        c=next(c for c in pump['evidence'] if c['section']=='6.1.5')
        assert c['source_reading_notes'] and c['source_quality_flags']==[] and 'Pump #1 may not be operating.' in c['original_text']
        query='Energy Meter Communication Fail'
        unknown=asset();unknown['options'].pop('energy_meter')
        disabled=asset();disabled['options']['energy_meter']=False
        for kind,a in [('unknown_option',unknown),('disabled_option',disabled)]:
            r=client.search(a,query,top_k=5)
            passed=not any(c['section']=='6.1.6' for c in r['evidence'])
            if kind=='unknown_option':passed=passed and r['status']=='APPLICABILITY_UNCONFIRMED' and any(x['field']=='options.energy_meter' for x in r['missing_conditions'])
            rows.append({'kind':kind,'status':r['status'],'passed':passed,'sections':[c['section'] for c in r['evidence']]})
        result={'scope':'additional dev confirmation queries, not used to select thresholds; not a formal held-out performance claim',
            'actual_default_worker':client.metadata,'source_reading_notes_reach_client':True,'rows':rows,'all_passed':all(x['passed'] for x in rows)}
        with out.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
        print(json.dumps({'all_passed':result['all_passed'],'rows':len(rows),'output':str(out)}),flush=True)
    finally:client.close()


if __name__=='__main__':main()
