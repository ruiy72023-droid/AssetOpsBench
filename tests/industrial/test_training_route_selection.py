import json
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/industrial'))
import legacy_training_guard


@pytest.mark.parametrize('configuration,allowed',[
    ({'selected_framework':'verl'},False),
    ({'selected_framework':'dual_comparison','formal_custom_training_enabled':True},True),
    ({'selected_framework':'dual_comparison','formal_custom_training_enabled':False},False),
])
def test_explicit_training_route_authorization_is_respected(tmp_path,monkeypatch,configuration,allowed):
    config=tmp_path/'configs/industrial/training_backend.json';config.parent.mkdir(parents=True);config.write_text(json.dumps(configuration))
    monkeypatch.setattr(legacy_training_guard,'__file__',str(tmp_path/'scripts/industrial/legacy_training_guard.py'))
    if allowed:legacy_training_guard.check()
    else:
        with pytest.raises(SystemExit,match='disabled'):legacy_training_guard.check()
