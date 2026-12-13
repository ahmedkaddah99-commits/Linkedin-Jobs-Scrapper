import json
from types import SimpleNamespace

import pytest
import requests

from backend.acquisition import public_transport as public
from backend.connectors.ats_router import fetch_ats_snapshot
from scripts.workbook_employer_dry_run import Transport, collect


def response(payload, status=200, **headers):
    r = requests.Response()
    r.url = "https://example.org/jobs"
    r.status_code = status
    r.headers.update(headers)
    r._content = json.dumps(payload).encode()
    return r


def test_stripe_redirect_uses_official_api_without_marketing_landing(tmp_path):
    class Source:
        def request(self, url, **kw):
            assert url == "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true"
            return response({"jobs": [{"id": 5, "title": "Engineer", "content": "Build software " * 20,
                                       "absolute_url": "https://stripe.com/jobs/5"}], "meta": {"total": 1}})
    row = dict(rank="1", batch="one", scope_notes="", career_url="https://boards.greenhouse.io/stripe", api_endpoint="", company_name="Stripe",
               company_website="", evidence_url="", source_platform="greenhouse")
    result, jobs = collect(row, Source(), tmp_path)
    assert result["status"] == "complete"
    assert (jobs[0]["source_tenant"], jobs[0]["job_id"]) == ("stripe", "5")


def test_lever_repeated_page_preserves_partial_and_full_sections():
    page = [{"id": str(i), "text": "Engineer", "hostedUrl": f"https://jobs.lever.co/abc/{i}",
             "descriptionPlain": "Introduction", "lists": [{"text": "Requirements", "content": "English"}],
             "additionalPlain": "Closing"} for i in range(100)]
    calls = []

    def request(url, **kw):
        calls.append(url)
        return response(page)

    result = fetch_ats_snapshot("https://jobs.lever.co/abc", "lever", requester=request, max_pages=4)
    assert [url.split("&limit=")[-1] for url in calls] == ["100&skip=0", "100&skip=100"]
    assert not result["complete_snapshot"] and len(result["jobs"]) == 100
    assert result["jobs"][0]["full_description"] == "Introduction\n<h2>Requirements</h2>\nEnglish\nClosing"


@pytest.mark.parametrize("flag", [True, False, None])
def test_ashby_preserves_listing_and_remote_flags(tmp_path, flag):
    class Source:
        def request(self, url, **kw):
            return response({"jobs": [{"id": "5", "title": "Engineer", "descriptionPlain": "Build software " * 20,
                                       "isListed": flag, "isRemote": False,
                                       "jobUrl": "https://jobs.ashbyhq.com/a/5",
                                       "applyUrl": "https://jobs.ashbyhq.com/a/5/application"}]})
    row = dict(rank="1", batch="one", scope_notes="", career_url="https://jobs.ashbyhq.com/a", api_endpoint="", company_name="A",
               company_website="", evidence_url="", source_platform="ashby")
    result, jobs = collect(row, Source(), tmp_path)
    assert jobs[0]["is_listed"] is flag and jobs[0]["is_remote"] is False


@pytest.mark.parametrize("status", [403, 429])
def test_cache_honors_target_throttle_without_rotating(monkeypatch, tmp_path, status):
    calls = []

    def send(*args):
        calls.append(args[1])
        return response({}, status, **{"Retry-After": "9"})

    monkeypatch.setattr(public, "send_once", send)
    t = Transport(tmp_path)
    t.client.pool = public.ProxyPool(members)
    for path in ["a", "a", "b"]:
        with pytest.raises(requests.HTTPError) as error:
            t.request("https://example.org/" + path)
        assert error.value.response.status_code == status
        assert error.value.response.headers["Retry-After"] == "9"
    assert t.client.pool.summary()["cooling"] == 0
    assert len(calls) == len(t.logs) == 1
    monkeypatch.setattr(public.time, "time", lambda: 10**10)
    monkeypatch.setattr(public, "send_once", lambda *args: response({"ok": True}))
    assert Transport(tmp_path).request("https://example.org/a").json()["ok"]


def members():
    return [SimpleNamespace(identifier=str(n), url=f"http://user:secret@proxy{n}:80") for n in range(3)]


def test_proxy_failover_exhaustion_and_refresh(monkeypatch):
    calls = []

    def send(method, url, payload, proxy, *args):
        calls.append(proxy)
        if len(calls) == 1:
            raise requests.exceptions.ProxyError(proxy)
        return response({})

    monkeypatch.setattr(public, "send_once", send)
    c = public.PublicClient(members, max_attempts=3)
    c.fetch("GET", "https://example.org/jobs")
    c.fetch("GET", "https://example.org/jobs")
    assert len(set(calls)) == 3 and c.pool.summary()["cooling"] == 1
    c.pool.refresh_at = 0
    c.pool.take()
    assert c.pool.summary()["eligible"] == 2
    with pytest.raises(ValueError, match="budget"):
        c.fetch("GET", "https://example.org/jobs")
    for p in members():
        c.pool.quarantine(p.identifier)
    with pytest.raises(ValueError, match="exhausted"):
        c.pool.take()
    assert "secret" not in repr(c.logs)


def test_retry_attempts_count_bytes(monkeypatch, tmp_path):
    replies = iter([response({}, 500), response({"ok": True})])
    monkeypatch.setattr(public, "send_once", lambda *args: next(replies))
    t = Transport(tmp_path)
    t.request("https://example.org")
    assert [(x["status"], x["retry"], x["bytes"]) for x in t.logs] == [(500, 0, 2), (200, 1, 12)]


@pytest.mark.parametrize("target", ["http://localhost", "https://user@site.org", "https://[::1]",
                                    "https://169.254.169.254", "http://127.1", "https://example.org:9000"])
def test_block_local_targets(target):
    with pytest.raises((ValueError, requests.ConnectionError)):
        public.public_address(target)


def test_pin_tls_and_revalidate_redirect(monkeypatch):
    def lookup(host, *args, **kw):
        return [(None, None, None, None, ("8.8.8.8" if host == "example.org" else "127.0.0.1", 443))]

    monkeypatch.setattr(public.socket, "getaddrinfo", lookup)
    req = requests.Request("GET", "https://example.org/jobs").prepare()
    adapter = public.PinnedAdapter()
    target, options = adapter.build_connection_pool_key_attributes(req, True)
    assert target["host"] == "8.8.8.8"
    assert options["assert_hostname"] == options["server_hostname"] == "example.org"
    send = public.send_once
    calls = []

    def redirect(*args):
        calls.append(args[1])
        if len(calls) == 1:
            return response({}, 302, Location="https://private.org/jobs")
        return send(*args)

    monkeypatch.setattr(public, "send_once", redirect)
    with pytest.raises(ValueError, match="nonpublic"):
        public.PublicClient().fetch("GET", req.url)
    assert len(calls) == 2


def test_uncached_availability_preserves_exact_error(monkeypatch, tmp_path):
    t = Transport(tmp_path, cache_responses=False)
    replies = iter([response("This role has closed", 410), response("Access denied", 404)])
    monkeypatch.setattr(public, "send_once", lambda *args: next(replies))
    with pytest.raises(requests.HTTPError) as error:
        t.request("https://example.org/jobs/1", allow_redirects=False)
    assert "closed" in error.value.response.text
    with pytest.raises(ValueError, match="challenge"):
        t.request("https://example.org/jobs/1", allow_redirects=False)
    assert len(t.logs) == 2 and not any(t.cache.iterdir())


def test_new_process_honors_route_and_target_holds(tmp_path,monkeypatch):
    path=tmp_path/'holds.db'
    monkeypatch.setenv('RUNR_TRANSPORT_COOLDOWNS',str(path))
    monkeypatch.setattr(public.random,'randrange',lambda n:0)
    attempts=[]
    def send(method,url,payload,proxy,*args):
        attempts.append(proxy)
        if len(attempts)==1:raise requests.exceptions.ProxyError(proxy)
        if len(attempts)==2:return response({},429,**{'Retry-After':'900'})
        return response({'ok':True})
    monkeypatch.setattr(public,'send_once',send)
    first=public.PublicClient(members)
    assert first.fetch('GET','https://example.org/listing').status_code==429
    second=public.PublicClient(members)
    with pytest.raises(requests.HTTPError) as failure:
        second.fetch('GET','https://example.org/next')
    assert failure.value.response.headers['Retry-After']=='900'
    assert not second.logs
    assert second.fetch('GET','https://different.org/listing').status_code==200
    assert attempts[2]==attempts[1]!=attempts[0]
    assert second.pool.summary()['cooling']==1
    assert b'secret' not in path.read_bytes() and b'example.org' not in path.read_bytes()
    monkeypatch.setattr(public.time,'time',lambda:10**10)
    assert public.PublicClient(members).fetch('GET','https://example.org/next').status_code==200
    assert attempts[-1]==attempts[0]
