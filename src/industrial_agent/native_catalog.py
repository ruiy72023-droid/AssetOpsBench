"""Frozen read-only original sample catalogue; no historical service path."""
import copy,hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
CATALOG=ROOT/'data/industrial/native_failure_catalog_20261113.json'
SHA256='5ab7b99b0d50ab25770e5f0a1116e28478f9e5cb7e9d0c59bfaa482d3b8b24eb'
def failure_modes(asset_class):
 raw=CATALOG.read_bytes()
 if hashlib.sha256(raw).hexdigest()!=SHA256:raise ValueError('native catalogue changed after freeze')
 catalog=json.loads(raw)
 records=[copy.deepcopy(d) for d in catalog['records'] if d.get('asset_class')==asset_class.lower()][:100]
 return {'source':'native_fmsr_catalog','records':records,'status':'FOUND' if records else 'NO_CATALOG_ENTRY','catalog_sha256':SHA256,'catalog_storage':'frozen_original_native_fixture'}
