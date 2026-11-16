"""Development-only gate calibration on actual pinned local Qwen models."""
import argparse
import copy
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from industrial_agent.rag.retrieval import Retriever
from industrial_agent.rag.neural import QwenRetrieval
from industrial_agent.rag.settings import profile


def full_asset():
    return {'brand':'Daikin','model':'EWWD-VZXS','controller':'MicroTech','revision':'08','cooling_type':'water_cooled',
        'options':{k:True for k in ['flexible_current_limit','demand_limit','setpoint_reset','energy_meter','rapid_recovery_module','leak_detector','oil_level_switch','high_temperature_application']},
        'configuration':{'external_fault_input_mode':'event','application_mode':'heat'}}


def asset_for(chunk):
    asset=full_asset()
    for r in chunk.get('applicability_requirements',[]):
        node=asset;parts=r['field'].split('.')
        for part in parts[:-1]:node=node.setdefault(part,{})
        node[parts[-1]]=r['equals']
    return asset


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);args=p.parse_args()
    out=Path(args.output)
    if out.exists():raise ValueError('immutable calibration report exists')
    neural=QwenRetrieval(device='cuda:0')
    retriever=Retriever(neural=neural,policy={'min_dense_similarity':-1,'min_reranker_score':0})
    by_section={c['section']:c for c in retriever.chunks}
    positives=[(c['title'],c['section']) for c in retriever.chunks[:20]]+[
        ('电流限制功能启用后输入越界，应该检查哪些信号和接线？','6.1.1'),
        ('需求限制输入报警','6.1.2'),('冷凝器2号水泵故障','6.1.5'),('电能表通信失败需要检查什么','6.1.6'),
        ('蒸发器进出水温倒置','6.2.4'),('冷凝水冻结报警，手册有哪些检查项','6.3.1'),
        ('冷凝器水流丢失，检查水泵过滤器和流量开关','6.3.2'),('紧急停机后复位前提','6.3.3'),
        ('蒸发器失流报警','6.3.4'),('制热高温应用接近高压边界时的正常停机','6.4.3'),
        ('抽空失败事件，为什么BMS可能看不到','6.4.4'),('油压传感器故障怎样检查毫伏信号','6.5.5')]
    negatives=['zzzxxyyqq999','航空发动机涡轮叶片裂纹','aircraft turbine blade fatigue','如何重置电子邮箱密码',
        '餐厅订位和菜单','stellar black hole merger gravitational waveform','income tax filing deadline','如何修改手机锁屏壁纸',
        'exact tightening torque in Nm for compressor bearing bolts','冷凝器换热管清洗剂的具体配方及配比',
        '2026年这台机组的购买价格是多少','oil pressure sensor calibration certificate serial number']
    rows=[]
    for query,section in positives:
        r=retriever.search(asset_for(by_section[section]),query,mode='hybrid_rerank',top_k=32)
        expected=next(e for e in r['evidence'] if e['section']==section)
        row={'query':query,'expected':section,'expected_reranker_score':expected['reranker_score'],
            'expected_dense_score':expected['dense_score'],'top_section':r['evidence'][0]['section'],'top_score':r['evidence'][0]['reranker_score']}
        rows.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    noanswers=[]
    for query in negatives:
        r=retriever.search(full_asset(),query,mode='hybrid_rerank',top_k=32)
        row={'query':query,'max_reranker_score':max(e['reranker_score'] for e in r['evidence']),
            'max_dense_score':max(e['dense_score'] for e in r['evidence']),'top_section':r['evidence'][0]['section']}
        noanswers.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
    summary={'minimum_positive_expected_reranker':min(r['expected_reranker_score'] for r in rows),
        'maximum_negative_reranker':max(r['max_reranker_score'] for r in noanswers),
        'minimum_positive_expected_dense':min(r['expected_dense_score'] for r in rows),
        'maximum_negative_dense':max(r['max_dense_score'] for r in noanswers)}
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x') as f:json.dump({'scope':'development calibration, not held-out evaluation','corpus_hash':retriever.corpus_hash,
        'models':neural.version,'positive':rows,'negative':noanswers,'summary':summary},f,ensure_ascii=False,indent=2)
    print(json.dumps(summary),flush=True)


if __name__=='__main__':main()
