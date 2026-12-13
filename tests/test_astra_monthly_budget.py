from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import patch
from io import BytesIO
import json

import pytest

from scripts import process_catalog_enrichment as worker


def test_monthly_reservations_survive_restart_and_parallel_workers(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'fixture')
    path = tmp_path / 'ledger'
    clients = [worker.NemoClient(path, 10) for _ in range(4)]
    month = datetime.now(timezone.utc).strftime('%Y-%m')
    with clients[0].db as db:
        db.executemany("INSERT INTO calls VALUES (?,?,?,?,?)", [
            ('previous', '2000-01-01', 5, 5, 'received'),
            ('spent', month+'-01', 5, 4.9996, 'received'),
            ('unknown', month+'-01', 0.0001, None, 'reserved')])
    assert clients[0].remaining() == pytest.approx(.0003)

    def invoke(client):
        try:
            client.for_version(str(id(client)), 'hash', 'example')
        except TimeoutError:
            return 'uncertain'
        except RuntimeError as exc:
            return str(exc)

    with patch.object(worker,'urlopen',side_effect=TimeoutError) as send, ThreadPoolExecutor(4) as pool:
        results = list(pool.map(invoke, clients))
        assert send.call_count == 1
        assert results.count('monthly_budget_exhausted') == 3
    for client in clients:
        client.db.close()
    restarted = worker.NemoClient(path, 5)
    assert 0 < restarted.remaining() < .0001
    assert restarted.db.execute("SELECT count(*) FROM version_requests").fetchone()[0] == 1
    restarted.db.close()


@pytest.mark.parametrize('limit,reset,ok', [(5,'monthly',True),(6,'monthly',False),(5,'daily',False)])
def test_provider_ceiling_is_required(limit,reset,ok,monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY','fixture')
    def send(request,timeout):
        data = dict(total_credits=10,total_usage=1,limit=limit,limit_reset=reset,limit_remaining=3)
        return BytesIO(json.dumps(dict(data=data)).encode())
    monkeypatch.setattr(worker,'urlopen',send)
    if ok:
        assert worker.credits_available()
    else:
        with pytest.raises(ValueError):
            worker.credits_available()
