from __future__ import annotations

import logging
from html import escape
from datetime import datetime, timezone
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlparse

import requests

from backend.domain.pipeline_jobs import stable_manual_job_id
from backend.acquisition.quality import normalize_source_timestamps
from backend.connectors.ats_expansions import EXPANSION_CONNECTORS, fetch_expansion_snapshot


LOGGER = logging.getLogger(__name__)
ATS_REQUEST_TIMEOUT_SECONDS = 20


def _host_matches(host: str, *suffixes: str) -> bool:
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in suffixes)


def detect_ats(url: str) -> str | None:
    host = (urlparse(str(url or "")).hostname or "").casefold()
    if _host_matches(host, "greenhouse.io"):
        return "greenhouse"
    if _host_matches(host, "lever.co"):
        return "lever"
    if _host_matches(host, "ashbyhq.com"):
        return "ashby"
    if _host_matches(host, "myworkdayjobs.com", "myworkdaysite.com", "workdayjobs.com"):
        return "workday"
    if _host_matches(host, "personio.de", "personio.com"):
        return "personio"
    if _host_matches(host, "recruitee.com"):
        return "recruitee"
    if _host_matches(host, "smartrecruiters.com"):
        return "smartrecruiters"
    if _host_matches(host, "softgarden.io", "softgarden.de"):
        return "softgarden"
    return None


def _path_segment(url: str, index: int = 0) -> str:
    segments = [segment for segment in urlparse(str(url or "")).path.split("/") if segment]
    if len(segments) <= index:
        return ""
    return segments[index]


def _greenhouse_board_token(url: str) -> str:
    host = (urlparse(str(url or "")).hostname or "").casefold()
    if host == "boards-api.greenhouse.io":
        segments = [segment for segment in urlparse(url).path.split("/") if segment]
        if "boards" in segments:
            board_index = segments.index("boards") + 1
            return segments[board_index] if len(segments) > board_index else ""
    return _path_segment(url)


def _lever_company_slug(url: str) -> str:
    return _path_segment(url)


def _age_hours(posted_at: str) -> float | None:
    if not posted_at:
        return None
    try:
        posted = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=timezone.utc)
    return round(max(0.0, (datetime.now(timezone.utc) - posted.astimezone(timezone.utc)).total_seconds() / 3600), 2)


def _normalize_greenhouse_job(job: dict[str, Any], board_token: str) -> dict[str, Any]:
    job_url = str(job.get("absolute_url") or "").strip()
    source_timestamps = normalize_source_timestamps(
        {**job, "source_ats": "greenhouse", "source_raw_payload": dict(job)},
        source_ats="greenhouse",
        provenance_url=job_url,
    )
    posted_at = str((source_timestamps.get("fields", {}).get("source_posted_at") or {}).get("value") or "")
    location_value = job.get("location") or {}
    location = str(location_value.get("name") or "").strip() if isinstance(location_value, dict) else ""
    departments = job.get("departments") if isinstance(job.get("departments"), list) else []
    offices = job.get("offices") if isinstance(job.get("offices"), list) else []
    metadata = job.get("metadata") if isinstance(job.get("metadata"), list) else []
    metadata_map = {
        str(item.get("name") or "").strip().casefold(): item.get("value")
        for item in metadata if isinstance(item, dict) and str(item.get("name") or "").strip()
    }
    return {
        "job_id": str(job.get("id") or stable_manual_job_id(job_url, prefix="greenhouse")),
        "title": str(job.get("title") or "").strip(),
        "url": job_url,
        "link": job_url,
        "source_url": job_url,
        "job_detail_url": job_url,
        "application_url": str(job.get("application_url") or job.get("apply_url") or "").strip(),
        "apply_link": str(job.get("apply_url") or job_url).strip(),
        "apply_link_source": "greenhouse",
        "company": board_token,
        "source_token": board_token,
        "source_display_name": f"{board_token} Greenhouse",
        "location": location,
        "location_raw": location,
        "location_collection": [location] if location else [],
        "department": ", ".join(str(item.get("name") or "").strip() for item in departments if isinstance(item, dict) and item.get("name")),
        "office": ", ".join(str(item.get("name") or "").strip() for item in offices if isinstance(item, dict) and item.get("name")),
        "requisition_id": str(job.get("requisition_id") or metadata_map.get("requisition id") or "").strip(),
        "categories": {"departments": departments, "offices": offices},
        "custom_fields": metadata,
        "source_status": str(job.get("status") or job.get("state") or "").strip(),
        "source_metadata": {
            "departments": departments,
            "offices": offices,
            "metadata": metadata,
            "custom_fields": metadata,
            "metadata_map": metadata_map,
            "categories": {"departments": departments, "offices": offices},
        },
        "source_raw_payload": dict(job),
        "source_posted_at": posted_at,
        "posted_at": posted_at,
        "source_timestamps": source_timestamps,
        "posted_time_text": posted_at,
        "posted_age_hours": _age_hours(posted_at),
        "full_description": str(job.get("content") or ""),
        "source_ats": "greenhouse",
    }


def _lever_description(job: dict[str, Any]) -> str:
    """Retain opening/body, every section and closing in one HTML document."""
    def block(html_key, plain_key):
        return str(job.get(html_key) or "") or escape(str(job.get(plain_key) or ""))
    opening = block("opening", "openingPlain")
    body = block("descriptionBody", "descriptionBodyPlain")
    parts = [opening, body] if opening or body else [block("description", "descriptionPlain")]
    for section in job.get("lists") or []:
        if not isinstance(section, dict):
            continue
        parts.extend(["<h2>" + escape(str(section.get("text") or "")) + "</h2>",
                      str(section.get("content") or "")])
    parts.append(block("additional", "additionalPlain"))
    return "\n".join(part for part in parts if part)


def _normalize_lever_job(job: dict[str, Any], company_slug: str) -> dict[str, Any]:
    job_detail_url = str(job.get("hostedUrl") or "").strip()
    application_url = str(job.get("applyUrl") or "").strip()
    job_url = job_detail_url or application_url
    categories = job.get("categories") or {}
    location = str(categories.get("location") or "").strip() if isinstance(categories, dict) else ""
    source_timestamps = normalize_source_timestamps(
        {**job, "source_ats": "lever", "source_raw_payload": dict(job)},
        source_ats="lever",
        provenance_url=job_detail_url or application_url,
    )
    posted_at = str((source_timestamps.get("fields", {}).get("source_posted_at") or {}).get("value") or "")
    commitment = str(categories.get("commitment") or "").strip() if isinstance(categories, dict) else ""
    return {
        "job_id": str(job.get("id") or stable_manual_job_id(job_url, prefix="lever")),
        "title": str(job.get("text") or "").strip(),
        "url": job_url,
        "link": job_url,
        "source_url": job_url,
        "job_detail_url": job_detail_url,
        "application_url": application_url,
        "apply_link": application_url or job_url,
        "apply_link_source": "lever",
        "company": company_slug,
        "source_token": company_slug,
        "source_display_name": f"{company_slug} Lever",
        "location": location,
        "location_raw": location,
        "location_collection": [location] if location else [],
        "department": str(categories.get("department") or "").strip() if isinstance(categories, dict) else "",
        "team": str(categories.get("team") or "").strip() if isinstance(categories, dict) else "",
        "employment_type": str(categories.get("commitment") or "").strip() if isinstance(categories, dict) else "",
        "commitment": commitment,
        "workplace_arrangement": str(job.get("workplaceType") or "").strip(),
        "salary": job.get("salaryRange") or {},
        "categories": categories,
        "custom_fields": job.get("customFields") or job.get("custom_fields") or {},
        "source_status": str(job.get("state") or job.get("status") or "").strip(),
        "source_metadata": {
            "categories": categories,
            "salaryRange": job.get("salaryRange"),
            "customFields": job.get("customFields") or job.get("custom_fields") or {},
        },
        "source_raw_payload": dict(job),
        "source_posted_at": posted_at,
        "posted_at": posted_at,
        "source_timestamps": source_timestamps,
        "posted_time_text": posted_at,
        "posted_age_hours": _age_hours(posted_at),
        "full_description": _lever_description(job),
        "source_ats": "lever",
    }


def fetch_ats_snapshot(
    url: str,
    ats: str,
    *,
    requester: Callable[..., Any] | None = None,
    timeout_seconds: int = ATS_REQUEST_TIMEOUT_SECONDS,
    max_pages: int = 1,
    max_requests: int = 0,
    enabled: bool = False,
    max_retries: int = 0,
    page_size: int = 100,
) -> dict[str, Any]:
    """Fetch one bounded public ATS listing snapshot with request metadata."""

    request = requester or requests.get
    normalized_ats = str(ats or "").strip().casefold()
    target_ats = detect_ats(url)
    if target_ats != normalized_ats:
        return {
            "jobs": [],
            "status": "invalid_target",
            "complete_snapshot": False,
            "credible_evidence": False,
            "request_url": url,
            "reason_code": "host_policy_mismatch",
            "host_policy": {
                "allowed": False,
                "target_ats": target_ats,
                "requested_ats": normalized_ats,
            },
        }
    if normalized_ats == "ashby":
        board_token = _path_segment(url)
        if not board_token:
            return {"jobs": [], "status": "invalid_target", "complete_snapshot": False,
                    "credible_evidence": False, "request_url": url}
        request_url = f"https://api.ashbyhq.com/posting-api/job-board/{quote(board_token, safe='')}"
        try:
            response = request(request_url, timeout=timeout_seconds, allow_redirects=False)
            # C2 strict response: redirects are not valid API snapshots.
            if response.status_code != 200:
                raise ValueError(f"Unexpected API HTTP {response.status_code}")
            response.raise_for_status()
            payload = response.json()
            raw_jobs = payload.get("jobs") if isinstance(payload, dict) else None
            if not isinstance(raw_jobs, list):
                raise ValueError("Ashby response has no jobs list")
        except (requests.RequestException, ValueError) as exc:
            LOGGER.warning("Ashby API request failed for %s: %s", url, exc)
            return {"jobs": [], "status": "failed", "complete_snapshot": False,
                    "credible_evidence": False, "request_url": request_url, "error": str(exc)}
        jobs = []
        for job in raw_jobs:
            if not isinstance(job, dict):
                continue
            job_url = str(job.get("jobUrl") or "").strip()
            apply_url = str(job.get("applyUrl") or "").strip()
            if not job_url or not apply_url or not job.get("id"):
                continue
            jobs.append({
                "job_id": str(job.get("id") or stable_manual_job_id(job_url, prefix="ashby")),
                "title": str(job.get("title") or "").strip(),
                "url": job_url, "link": job_url, "source_url": job_url,
                "job_detail_url": job_url, "application_url": apply_url,
                "apply_link": apply_url, "apply_link_source": "ashby",
                "company": board_token, "source_token": board_token,
                "location": str(job.get("location") or "").strip(),
                "location_raw": str(job.get("location") or "").strip(),
                "department": str(job.get("department") or "").strip(),
                "employment_type": str(job.get("employmentType") or "").strip(),
                "full_description": str(job.get("descriptionPlain") or job.get("descriptionHtml") or ""),
                "is_listed": job.get("isListed") if isinstance(job.get("isListed"), bool) else None,
                "is_remote": job.get("isRemote") if isinstance(job.get("isRemote"), bool) else None,
                "source_ats": "ashby", "source_raw_payload": dict(job),
            })
        complete = bool(jobs) and len({job["job_id"] for job in jobs}) == len(raw_jobs)
        jobs = list({job["job_id"]: job for job in jobs}.values())
        return {
            "jobs": jobs, "status": "completed" if complete else "partial", "status_code": response.status_code,
            "complete_snapshot": complete, "pagination_complete": complete,
            "credible_evidence": complete, "stop_reason": "pagination_complete" if complete else "invalid_or_empty",
            "request_url": request_url, "resolved_url": str(getattr(response, "url", "") or request_url),
            "pages_fetched": 1, "requests_made": 1,
            "source_reported_count": len(raw_jobs),
        }
    if normalized_ats == "greenhouse":
        board_token = _greenhouse_board_token(url)
        if not board_token:
            LOGGER.warning("Unable to derive a Greenhouse board token from %s; falling through to proxy.", url)
            return {
                "jobs": [],
                "status": "invalid_target",
                "complete_snapshot": False,
                "credible_evidence": False,
                "request_url": url,
            }
        request_url = f"https://boards-api.greenhouse.io/v1/boards/{quote(board_token, safe='')}/jobs?content=true"
        jobs: list[dict[str, Any]] = []
        last_response = None
        total_reported = None
        pages_fetched = 0
        page_limit = max(1, min(20, int(max_pages)))
        if int(max_requests or 0) > 0:
            page_limit = min(page_limit, max(1, int(max_requests)))
        pagination_complete = False
        try:
            for page in range(page_limit, 0, -1):
                page_number = page_limit - page + 1
                page_url = request_url if page_number == 1 else f"{request_url}&page={page_number}"
                response = request(page_url, timeout=timeout_seconds, allow_redirects=False)
                if response.status_code != 200:
                    raise ValueError(f"Unexpected API HTTP {response.status_code}")
                response.raise_for_status()
                payload = response.json()
                last_response = response
                page_jobs = payload.get("jobs") if isinstance(payload, dict) else None
                if not isinstance(page_jobs, list) or any(not isinstance(item, dict) or not item.get("id") for item in page_jobs):
                    raise ValueError("Malformed Greenhouse jobs list")
                previous_ids = {str(item["id"]) for item in jobs}
                page_ids = [str(item["id"]) for item in page_jobs]
                if len(set(page_ids)) != len(page_ids) or previous_ids.intersection(page_ids):
                    raise ValueError("Repeated Greenhouse posting ID")
                jobs.extend(page_jobs)
                pages_fetched += 1
                meta = payload.get("meta") if isinstance(payload, dict) else {}
                if isinstance(meta, dict) and "total" in meta:
                    count = int(str(meta["total"]))
                    if count < len(jobs) or total_reported not in (None, count):
                        raise ValueError("Inconsistent Greenhouse total")
                    total_reported = count
                if not page_jobs and (not jobs or total_reported not in (None, len(jobs))):
                    raise ValueError("Unexpected empty Greenhouse page")
                if len(jobs) == total_reported or (total_reported is None and len(page_jobs) < 100):
                    pagination_complete = True
                    break
        except (requests.RequestException, ValueError) as exc:
            LOGGER.warning("Greenhouse API request failed for %s; falling through to proxy: %s", url, exc)
            return {
                "jobs": [_normalize_greenhouse_job(job, board_token) for job in jobs],
                "status": "partial" if jobs else "failed",
                "stop_reason": "invalid_or_incomplete_page",
                "complete_snapshot": False,
                "credible_evidence": False,
                "request_url": request_url,
                "error": str(exc),
                "pages_fetched": pages_fetched,
                "requests_made": page_number,
                "pagination_complete": False,
            }
        stop_reason = "pagination_complete" if pagination_complete else (
            "max_requests"
            if int(max_requests or 0) > 0 and int(max_requests) < int(max_pages)
            else "max_pages"
        )
        return {
            "jobs": [_normalize_greenhouse_job(job, board_token) for job in jobs or [] if isinstance(job, dict)],
            "status": "completed" if pagination_complete else "partial",
            "status_code": int(getattr(last_response, "status_code", 200) or 200),
            "complete_snapshot": pages_fetched > 0 and pagination_complete,
            "pagination_complete": pagination_complete,
            "stop_reason": stop_reason,
            "credible_evidence": pages_fetched > 0,
            "request_url": request_url,
            "resolved_url": str(getattr(last_response, "url", "") or request_url),
            "redirected": str(getattr(last_response, "url", "") or request_url).rstrip("/") != request_url.rstrip("/"),
            "pages_fetched": pages_fetched,
            "requests_made": pages_fetched,
            "source_reported_count": total_reported or len(jobs),
            # Independent source-reported total (the ``meta.total`` value).  This
            # is the authoritative denominator for completeness reconciliation.
            "source_reported_total": total_reported,
        }

    if normalized_ats == "lever":
        company_slug = _lever_company_slug(url)
        if not company_slug:
            LOGGER.warning("Unable to derive a Lever company slug from %s; falling through to proxy.", url)
            return {
                "jobs": [],
                "status": "invalid_target",
                "complete_snapshot": False,
                "credible_evidence": False,
                "request_url": url,
            }
        request_url = f"https://api.lever.co/v0/postings/{quote(company_slug, safe='')}?mode=json"
        postings: list[dict[str, Any]] = []
        seen_posting_ids: set[str] = set()
        last_response = None
        pages_fetched = 0
        page_limit = max(1, min(20, int(max_pages)))
        if int(max_requests or 0) > 0:
            page_limit = min(page_limit, max(1, int(max_requests)))
        pagination_complete = False
        try:
            for page_number in range(1, page_limit + 1):
                page_url = f"{request_url}&limit={100}&skip={100 * (page_number - 1)}"
                response = request(page_url, timeout=timeout_seconds, allow_redirects=False)
                if response.status_code != 200:
                    raise ValueError(f"Unexpected API HTTP {response.status_code}")
                response.raise_for_status()
                payload = response.json()
                last_response = response
                if not isinstance(payload, list):
                    raise ValueError("Lever response has no postings list")
                page_postings = payload
                if not page_postings and not postings:
                    raise ValueError("Empty Lever response")
                if len(page_postings) > 100:
                    raise ValueError("Lever page exceeds requested limit")
                for item in page_postings:
                    if not isinstance(item, dict) or not item.get("id"):
                        raise ValueError("Lever posting has no stable ID")
                    posting_id = str(item["id"])
                    if posting_id in seen_posting_ids:
                        raise ValueError("Lever repeated posting ID; snapshot incomplete")
                    seen_posting_ids.add(posting_id)
                    postings.append(item)
                pages_fetched += 1
                if len(page_postings) < 100:
                    pagination_complete = True
                    break
        except (requests.RequestException, ValueError) as exc:
            LOGGER.warning("Lever API request failed for %s; falling through to proxy: %s", url, exc)
            return {
                "jobs": [_normalize_lever_job(job, company_slug) for job in postings],
                "status": "partial" if postings else "failed",
                "stop_reason": "invalid_or_incomplete_page",
                "complete_snapshot": False,
                "credible_evidence": False,
                "request_url": request_url,
                "error": str(exc),
                "pages_fetched": pages_fetched,
                "requests_made": page_number,
                "pagination_complete": False,
            }
        stop_reason = "pagination_complete" if pagination_complete else (
            "max_requests"
            if int(max_requests or 0) > 0 and int(max_requests) < int(max_pages)
            else "max_pages"
        )
        return {
            "jobs": [_normalize_lever_job(job, company_slug) for job in postings if isinstance(job, dict)],
            "status": "completed" if pagination_complete else "partial",
            "status_code": int(getattr(last_response, "status_code", 200) or 200),
            "complete_snapshot": pages_fetched > 0 and pagination_complete,
            "pagination_complete": pagination_complete,
            "stop_reason": stop_reason,
            "credible_evidence": pages_fetched > 0,
            "request_url": request_url,
            "resolved_url": str(getattr(last_response, "url", "") or request_url),
            "redirected": str(getattr(last_response, "url", "") or request_url).rstrip("/") != request_url.rstrip("/"),
            "pages_fetched": pages_fetched,
            "requests_made": pages_fetched,
            "source_reported_count": len(postings),
        }

    if normalized_ats in EXPANSION_CONNECTORS:
        return fetch_expansion_snapshot(
            url,
            normalized_ats,
            requester=requester,
            enabled=enabled,
            max_requests=max_requests,
            max_pages=max_pages,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
            page_size=page_size,
        )
    return {
        "jobs": [],
        "status": "unsupported",
        "complete_snapshot": False,
        "credible_evidence": False,
        "request_url": url,
        "reason_code": "unsupported_ats",
        "host_policy": {"allowed": True, "target_ats": target_ats},
    }


def fetch_ats_jobs(url: str, ats: str) -> list[dict]:
    """Backward-compatible list-only adapter used by existing user-owned flows."""

    return list(fetch_ats_snapshot(url, ats).get("jobs") or [])


__all__ = [
    "ATS_REQUEST_TIMEOUT_SECONDS",
    "detect_ats",
    "fetch_ats_snapshot",
    "fetch_ats_jobs",
]
