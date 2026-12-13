from concurrent.futures import ThreadPoolExecutor
import threading
from types import SimpleNamespace

import pytest
import requests

from backend.acquisition import public_transport as transport


def test_parallel_calls_cannot_spend_same_allowance(monkeypatch):
    client = transport.PublicClient(max_bytes=12)
    first, release, second = threading.Event(), threading.Event(), threading.Event()
    limits = []

    def send(*args):
        limits.append(args[5])
        if len(limits) == 1:
            first.set()
            assert release.wait(3)
        else:
            second.set()
        result = requests.Response()
        result.status_code = 200
        result._content = b'abcdef'
        return result

    monkeypatch.setattr(transport, 'send_once', send)
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(client.fetch, 'GET', 'https://example.org')
        assert first.wait(2)
        b = pool.submit(client.fetch, 'GET', 'https://example.net')
        assert not second.wait(.15)
        release.set()
        assert a.result().ok and b.result().ok
    assert limits == [12, 6]
    assert client.received == 12 and client.reserved == 0
    with pytest.raises(ValueError, match='request_budget'):
        client.fetch('GET', 'https://example.com')


@pytest.mark.parametrize('status', [200, 429])
def test_partial_body_is_charged_without_retry_and_throttle_survives(monkeypatch, status):
    def send(*args, **kwargs):
        resp = requests.Response()
        resp.status_code = status
        resp.headers['Retry-After'] = '123'
        resp.raw = SimpleNamespace(tell=lambda: 7, close=lambda: None)
        resp.iter_content = lambda size: iter([b'first', b'xx'])
        return resp

    monkeypatch.setattr(transport.PinnedAdapter, 'send', send)
    client = transport.PublicClient(max_bytes=6)
    if status == 429:
        assert client.fetch('GET', 'https://example.org').status_code == 429
        with pytest.raises(requests.HTTPError) as exc:
            client.fetch('GET', 'https://example.org')
        assert exc.value.response.headers['Retry-After'] == '123'
    else:
        with pytest.raises(ValueError, match='response_budget'):
            client.fetch('GET', 'https://example.org')
    assert client.received == 7 and not client.reserved and client.attempts == 1
    assert client.logs[0]['status'] == status
