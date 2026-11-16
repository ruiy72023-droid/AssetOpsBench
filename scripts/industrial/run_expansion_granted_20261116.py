"""Current online entry: requires explicit user approval of the egress scope.

The overall 14-stage instruction was rejected as insufficient egress approval
by automatic review. Do not call the prepared legacy adapter directly. A new
grant may be recorded only after the user explicitly answers the scope request.
"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_expansion_campaign_20261116 as campaign


def require_grant(path, batch):
    if not path.is_file():
        raise ValueError('Explicit user egress approval pending; no request permitted')
    grant = campaign.read(path)
    scope = campaign.read(campaign.OUT / 'egress_scope.json')
    expected = {'schema': 'expansion_explicit_egress_grant_v1', 'approved': True,
                'operation_id': campaign.OP_ID,
                'manifest_sha256': campaign.sha(campaign.OUT / 'manifest.json'),
                'scope_sha256': campaign.sha(campaign.OUT / 'egress_scope.json'),
                'endpoint': scope['endpoint'], 'models': scope['models']}
    if any(grant.get(k) != v for k, v in expected.items()):
        raise ValueError('Egress grant does not bind the prepared scope')
    if batch not in grant.get('approved_batches', []):
        raise ValueError('Batch outside explicit approval')
    if not grant.get('explicit_user_reply') or not grant.get('user_reply_reference'):
        raise ValueError('Actual explicit user reply required; overall-plan instruction is insufficient')
    if not isinstance(grant.get('expires_unix'), (int, float)) or time.time() >= grant['expires_unix']:
        raise ValueError('Egress grant expired')
    return grant


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--batch', required=True, type=int)
    p.add_argument('--grant', required=True, type=Path)
    args = p.parse_args()
    require_grant(args.grant, args.batch)
    print(json.dumps(campaign.execute(args.batch), ensure_ascii=False))
