"""Honor the user's persisted choice of the official verl training route."""
import json
from pathlib import Path


def check():
    selected=Path(__file__).resolve().parents[2]/'configs/industrial/training_backend.json'
    if selected.exists():
        config=json.loads(selected.read_text())
        enabled=config.get('formal_custom_training_enabled',config.get('selected_framework')!='verl')
        if not enabled:
            raise SystemExit('Custom training is disabled by the selected project configuration. Use the authorized framework route; never relabel the custom implementation as verl.')
