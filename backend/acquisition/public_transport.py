"""Public vacancy requests with bounded retries, TLS hostname verification and IP pinning."""
from __future__ import annotations

from collections import Counter
from email.utils import parsedate_to_datetime
import ipaddress
import os
from .transport_cooldowns import Cooldowns
import random
import socket
import threading
import time
from urllib.parse import urljoin, urlsplit

import requests


def public_address(url):
    parsed = urlsplit(url)
    host = parsed.hostname
    if (parsed.scheme not in ("http", "https") or not host or parsed.username is not None
            or "\\" in parsed.netloc or "%" in parsed.netloc
            or parsed.port not in (None, 443 if parsed.scheme == "https" else 80)):
        raise ValueError("unsafe_public_destination")
    try:
        answers = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        raise requests.ConnectionError("dns_failure") from None
    addresses = [ipaddress.ip_address(a[4][0]) for a in answers]
    if not addresses or any(not ip.is_global or ip.is_multicast or
                            (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                             or ip in ipaddress.ip_network("64:ff9b::/96"))) for ip in addresses):
        raise ValueError("nonpublic_dns_answer")
    return str(min(addresses, key=lambda ip: ip.version))


class UnsafeDestination(Exception):
    pass


class PinnedAdapter(requests.adapters.HTTPAdapter):
    """Override the socket target, retaining the validated DNS name for SNI and Host."""
    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        target, options = super().build_connection_pool_key_attributes(request, verify, cert)
        if target["scheme"] == "https":
            options.update(server_hostname=target["host"], assert_hostname=target["host"])
        try:
            target["host"] = public_address(request.url)
        except ValueError as exc:
            raise UnsafeDestination(str(exc)) from None
        return target, options


class ResponseBudgetExceeded(requests.RequestException):
    pass


def send_once(method, url, payload, proxy, timeout, byte_limit, deadline, headers):
    request = requests.Request(method, url, json=payload, headers=headers).prepare()
    request.headers["Host"] = urlsplit(request.url).netloc
    # Adapter.send deliberately bypasses Session's automatic redirect body reads.
    adapter = PinnedAdapter(max_retries=0)
    try:
        response = adapter.send(request, stream=True, timeout=(min(10, timeout), timeout),
                                proxies={"https": proxy} if proxy else {})
        with response:
            content = bytearray()
            try:
                for chunk in response.iter_content(min(65536, byte_limit)):
                    if (len(content) + len(chunk) > byte_limit or response.raw.tell() > byte_limit
                            or time.monotonic() > deadline):
                        raise ResponseBudgetExceeded("response_budget_exhausted")
                    content.extend(chunk)
            except requests.RequestException as exc:
                response.wire_bytes = response.raw.tell() or len(content)
                # A throttle header remains authoritative even on a truncated body.
                if response.status_code in (403, 429) or (
                    response.status_code >= 500 and response.headers.get("Retry-After")
                ):
                    content.clear()
                else:
                    exc.response = response
                    raise
            response._content = bytes(content)
            response._content_consumed = True
            response.wire_bytes = response.raw.tell() or len(content)
            return response
    finally:
        adapter.close()


def retry_delay(header):
    try:
        if header.isdecimal() and len(header)<=12:
            return max(1, int(header))
        return max(1, parsedate_to_datetime(header).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, AttributeError):
        return 60


class ProxyPool:
    def __init__(self, loader, holds=None):
        self.holds=holds
        self.loader = loader
        self.members = {}
        self.cooldown = {}
        self.position = 0
        self.refresh_at = 0
        self.lock = threading.Lock()
        self.metrics = Counter()

    def take(self):
        with self.lock:
            now = time.monotonic()
            if now >= self.refresh_at:
                try:
                    members = {p.identifier: p.url for p in self.loader()}
                    if not members:
                        raise ValueError("empty")
                    self.members = members
                    self.position = random.randrange(len(members))
                    self.cooldown = {k: v for k, v in self.cooldown.items() if k in members and v > now}
                    self.refresh_at = now + 300
                except Exception:
                    self.refresh_at = now + 30
                    self.metrics["refresh_errors"] += 1
            keys = tuple(self.members)
            for _ in keys:
                key = keys[self.position % len(keys)]
                self.position += 1
                if self.cooldown.get(key, 0) <= now:
                    prior=self.holds.active("route",key) if self.holds else None
                    if prior:
                        self.cooldown[key]=now+max(0,prior[0]-time.time())
                        continue
                    return key, self.members[key]
            self.metrics["exhausted"] += 1
            raise ValueError("webshare_pool_exhausted")

    def quarantine(self, key):
        with self.lock:
            if self.holds:self.holds.save("route",key,120)
            self.cooldown[key] = time.monotonic() + 120
            self.metrics["quarantined"] += 1

    def summary(self):
        with self.lock:
            held = sum(t > time.monotonic() for t in self.cooldown.values())
            return dict(self.metrics, listed=len(self.members), cooling=held, eligible=len(self.members)-held)


class PublicClient:
    def __init__(self, loader=None, max_attempts=5000, seconds=3600, max_bytes=256 << 20):
        path=os.getenv("RUNR_TRANSPORT_COOLDOWNS")
        self.holds=Cooldowns(path) if path else None
        self.pool = ProxyPool(loader,self.holds) if loader else None
        self.deadline = time.monotonic() + seconds
        self.max_attempts = max_attempts
        self.max_bytes = max_bytes
        self.lock = threading.Lock()
        self.hosts = {}
        self.logs = []
        self.budget = threading.Condition(self.lock)
        self.attempts = self.received = self.reserved = 0
        self.slots = threading.BoundedSemaphore(12)

    def fetch(self, method, url, payload=None, allow_redirects=True, timeout=35, headers=None):
        deadline = min(self.deadline, time.monotonic() + 60)
        headers = {"User-Agent": "Runr/1.0 (public vacancy collection)", "Accept": "application/json,text/html,*/*",
                   **(headers or {})}
        if any(k.lower() in {"cookie", "authorization", "proxy-authorization", "host"} for k in headers):
            raise ValueError("sensitive_public_header")
        retries = redirects = 0
        while True:
            host = urlsplit(url).hostname
            with self.lock:
                pace, slots, state = self.hosts.setdefault(host, (threading.Lock(), threading.BoundedSemaphore(2),
                                                                 {"next": 0, "until": 0}))
            with slots, self.slots:
                with pace:
                    time.sleep(max(0, state["next"] - time.monotonic()))
                    if self.holds:
                        prior=self.holds.active("source",host)
                        if prior:
                            until=time.monotonic()+max(0,prior[0]-time.time())
                            if until>state["until"]:
                                state.update(until=until,status=prior[1],retry=prior[2])
                    if state["until"] > time.monotonic():
                        response = requests.Response()
                        response.status_code = state["status"]
                        response.headers["Retry-After"] = state["retry"]
                        response.url = url
                        raise requests.HTTPError("source_cooldown", response=response)
                    state["next"] = time.monotonic() + .35
                if self.pool and urlsplit(url).scheme == "https":
                    route, proxy = self.pool.take()
                else:
                    route, proxy = None, None
                with self.budget:
                    start = time.monotonic()
                    if start >= deadline or self.attempts >= self.max_attempts or self.received >= self.max_bytes:
                        raise ValueError("request_budget_exhausted")
                    limit = min(32 << 20, self.max_bytes - self.received - self.reserved)
                    if limit <= 0:
                        # Release all slots before retrying admission and recheck source cooldown.
                        self.budget.wait(timeout=min(1, deadline-start))
                        continue
                    self.reserved += limit
                    self.attempts += 1
                entry = dict(host=host, method=method, status=0, bytes=0, retry=retries,
                             redirect=redirects, proxy=bool(proxy), error="")
                try:
                    response = send_once(method, url, payload, proxy, min(timeout, deadline-start),
                                         limit, deadline, headers)
                    entry.update(status=response.status_code, bytes=getattr(response, "wire_bytes", len(response.content)))
                    if proxy and response.status_code == 407:
                        raise requests.exceptions.ProxyError("proxy_auth")
                except UnsafeDestination as exc:
                    entry["error"] = "UnsafeDestination"
                    raise ValueError(str(exc)) from None
                except requests.RequestException as exc:
                    entry["error"] = type(exc).__name__
                    if exc.response is not None:
                        entry.update(status=exc.response.status_code, bytes=getattr(exc.response, "wire_bytes", 0))
                    if isinstance(exc, ResponseBudgetExceeded):
                        raise ValueError("response_budget_exhausted") from None
                    if proxy and isinstance(exc, (requests.ConnectionError, requests.Timeout)):
                        self.pool.quarantine(route)
                    if retries < 2 and isinstance(exc, (requests.ConnectionError, requests.Timeout)):
                        retries += 1
                        continue
                    raise requests.ConnectionError(entry["error"]) from None
                finally:
                    entry["duration_ms"] = round((time.monotonic()-start)*1000)
                    with self.budget:
                        self.reserved -= limit
                        self.received += entry["bytes"]
                        self.logs.append(entry)
                        self.budget.notify_all()
                status = response.status_code
                retry = response.headers.get("Retry-After", "")
                if status in (403, 429) or (status >= 500 and retry):
                    with pace:
                        if not (retry.isdecimal() and len(retry)<=12):
                            try:
                                if len(retry)>64:raise ValueError()
                                parsedate_to_datetime(retry)
                            except (ValueError,TypeError,OverflowError):
                                retry="60"
                        delay=retry_delay(retry)
                        if self.holds:self.holds.save("source",host,delay,status,retry)
                        until = time.monotonic() + delay
                        if until > state["until"]:
                            state.update(until=until, retry=retry or "60", status=status)
                elif status in (500, 502, 503, 504) and retries < 1:
                    retries += 1
                    time.sleep(1)
                    continue
                if allow_redirects and response.is_redirect:
                    if redirects >= 4 or method != "GET":
                        raise ValueError("redirect_limit_or_unsafe_method")
                    target = urljoin(url, response.headers["Location"])
                    if urlsplit(url).scheme == "https" and urlsplit(target).scheme != "https":
                        raise ValueError("insecure_redirect")
                    url = target
                    redirects += 1
                    continue
                return response
