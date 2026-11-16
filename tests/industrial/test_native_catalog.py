import hashlib,json
import pytest
from industrial_agent import native_catalog as catalog

def test_actual_original_sample_has_pump_but_no_invented_chiller():
 result=catalog.failure_modes('Pump')
 assert result['status']=='FOUND' and len(result['records'])==1
 original=json.loads((catalog.ROOT/'src/couchdb/scenarios_data/shared/fmea/failure_modes_sample.json').read_text())
 if isinstance(original,dict):original=[original]
 assert result['records'][0]['failure_modes']==original[0]['failure_modes']
 assert catalog.failure_modes('Chiller')['status']=='NO_CATALOG_ENTRY'
 result['records'][0]['failure_modes']=[]
 assert catalog.failure_modes('pump')['records'][0]['failure_modes']

def test_tampered_catalogue_rejected(tmp_path,monkeypatch):
 path=tmp_path/'catalog.json';path.write_text('{"records":[]}');monkeypatch.setattr(catalog,'CATALOG',path)
 with pytest.raises(ValueError,match='changed after freeze'):catalog.failure_modes('pump')
