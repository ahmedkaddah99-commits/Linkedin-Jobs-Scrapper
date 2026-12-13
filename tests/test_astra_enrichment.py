import json
import pytest
from scripts import process_catalog_enrichment as worker


@pytest.mark.parametrize('flag,reason', [(False,'source_explicitly_hidden'),(None,'source_listing_visibility_unknown')])
def test_hidden_is_inactive_before_paid_call(monkeypatch,flag,reason):
    writes=[]
    monkeypatch.setattr(worker,'execute',lambda sql,params: writes.append((sql,params)))
    row={'current_version_id':'version','version_payload_json':json.dumps({'is_listed':flag})}
    assert worker.process(row,'token',lambda _:pytest.fail('paid'))==reason
    assert len(writes)==1 and "state='inactive'" in writes[0][0]
    assert writes[0][1][-2:]==('version','token')

