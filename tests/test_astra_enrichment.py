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



def test_payment_required_does_not_consume_version_or_retry(monkeypatch,tmp_path):
    from urllib.error import HTTPError
    monkeypatch.setenv('OPENROUTER_API_KEY','fixture')
    calls=[]
    def failed(*args,**kwargs):
        calls.append(1)
        raise HTTPError('https://example.test',402,'payment',{},None)
    monkeypatch.setattr(worker,'urlopen',failed)
    client=worker.NemoClient(tmp_path/'ledger.db',10)
    for version in ('first','second'):
        with pytest.raises(RuntimeError,match='provider_http_402'):
            client.for_version(version,'hash','example')
    assert len(calls)==1
    assert client.db.execute('select count(*) from version_requests').fetchone()[0]==0
    assert client.remaining()==10
    client.db.close()
