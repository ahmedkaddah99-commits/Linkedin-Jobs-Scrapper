import json
import time

import pytest

from backend.acquisition.employer_rounds import drain_import, next_batch, summary
from scripts import priority_employer_collection as run


@pytest.mark.parametrize('mode', ['success', 'oversize', 'interrupted'])
def test_chunked_employer_ack_and_recovery(tmp_path, monkeypatch, mode):
    db = run.connect(tmp_path / 'registry.db')
    run.record_success(db, dict(rank='1', company_name='A', career_url='https://example.org/a'),
                       jobs=1, method='feed', coverage='complete', evidence='receipt',
                       at='2026-11-13T12:00:00+00:00')
    rid, (source,) = next_batch(db, 1)
    monkeypatch.setattr(run, 'MAX_DELIVERY_BYTES', 16)
    jobs = [dict(id=1), dict(id=2)]
    calls = []

    def deliver(payload, stamp):
        assert stamp == source['claim_started'] and len(payload) <= 16
        assert summary(db)['states'] == {'delivering': 1}
        calls.append(json.loads(payload)['id'])
        if mode == 'interrupted' and len(calls) == 1:
            raise RuntimeError('import interrupted')

    if mode == 'interrupted':
        with pytest.raises(RuntimeError, match='interrupted'):
            run.deliver_focus(db, rid, source, jobs, 2, 'complete', time.monotonic(), deliver)
        drain_import(db, deliver)
        assert calls == [1, 1] and summary(db)['states'] == {'running': 1}
        _, (new,) = next_batch(db, 1)
        assert new['claim'] != source['claim']
        return
    if mode == 'oversize':
        jobs.insert(0, dict(id='x'*32))
    run.deliver_focus(db, rid, source, jobs, len(jobs), 'complete', time.monotonic(), deliver)
    if mode == 'oversize':
        assert db.execute('SELECT coverage FROM priority_employers').fetchone()[0] == 'delivery_limit'
    assert calls == [1, 2]
    assert summary(db)['focus_jobs'] == 2
    assert summary(db)['states'] == ({'failed': 1} if mode == 'oversize' else {'completed': 1})
    assert db.execute('SELECT count(*) FROM employer_outbox').fetchone()[0] == 0
