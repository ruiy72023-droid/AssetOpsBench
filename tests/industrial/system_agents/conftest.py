"""Optional source artifacts for engineering runs; never model demonstrations."""
import json
import os
from pathlib import Path
import shutil
import pytest


@pytest.fixture(autouse=True)
def retain_engineering_sources(monkeypatch, request):
    destination = os.getenv('SYSTEM_ENGINEERING_EVIDENCE')
    if not destination:
        return
    from industrial_agent.system_agents.domain import DomainSession
    from industrial_agent.benchmark import read_run
    original = DomainSession.close
    def close(domain):
        target = Path(destination) / domain.rt.env.run_id
        target.mkdir(parents=True, exist_ok=True)
        (target / 'raw.json').write_text(json.dumps(read_run(domain.rt.env.run_id), ensure_ascii=False))
        (target / 'engineering_source.json').write_text(json.dumps({
            'test': request.node.nodeid, 'scripted_only': True,
            'model_performance_credit': False, 'source_run': str(domain.root)}, ensure_ascii=False))
        if domain.audit_path.exists():
            shutil.copyfile(domain.audit_path, target / 'system_agent_audit.jsonl')
        original(domain)
    monkeypatch.setattr(DomainSession, 'close', close)
