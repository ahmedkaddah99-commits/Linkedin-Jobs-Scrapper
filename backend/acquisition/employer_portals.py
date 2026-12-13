"""Employer-scoped public German searches. No inferred visibility or search-based closure.

Uses omkarcloud/xing-scraper aae1a4c public queries and template section ordering,
and omkarcloud/stepstone-scraper 59f0c30 app extraction adapted to stdlib JSON.
Both MIT, see portal_LICENSE.txt. All sockets belong to Runr's bounded transport.
"""
import json
import re
from urllib.parse import quote, urlsplit

from .xing_queries import GETJOBDETAILS, JOBSEARCHBYQUERY


def app(html, name):
    for marker in (f'window.__PRELOADED_STATE__["{name}"] = ', f"window.__PRELOADED_STATE__.{name} = "):
        if marker in html:
            body = html.split(marker, 1)[1].lstrip()
            body = re.sub(r"^\{\s*props:\s*", "", body)
            return json.JSONDecoder().raw_decode(re.sub(r":\s*undefined(?=\s*[,}])", ":null", body))[0]
    raise ValueError("missing_stepstone_state")


def xing(get, operation, query, variables):
    payload = get("https://www.xing.com/xing-one/api", allow_redirects=False, json={
        "operationName": operation, "query": query, "variables": variables}).json()
    if payload.get("errors"):
        raise ValueError("xing_graphql_errors")
    return payload["data"]


def xing_page(get, keyword, city, page):
    data = xing(get, "JobSearchByQuery", JOBSEARCHBYQUERY, {
        "query": {"keywords": keyword, "location": {"text": city}},
        "consumer": "loggedout.web.jobs.conv_search_results.center",
        "limit": 20, "offset": (page-1)*20, "sort": "relevance", "returnAggregations": False,
    })["jobSearchByQuery"]
    query = data["searchQuery"]["body"]
    if query["keywords"] != keyword or query["location"]["text"] != city:
        raise ValueError("xing_filter_drift")
    count = data["boundedTotal"]
    return [r["jobDetail"] for r in data["collection"]], count["total"], count["countType"] == "EXACT"


def stepstone_page(get, keyword, city, page):
    def slug(value):
        return quote("-".join(value.lower().split()), safe="")
    url = f"https://www.stepstone.de/jobs/{slug(keyword)}/in-{slug(city)}?radius=30"
    html = get(url + (f"&page={page}" if page > 1 else ""), allow_redirects=False).text
    data = app(html, "app-unifiedResultlist")["searchResults"]
    filters = data["categorization"]
    if ((filters["what"], filters["where"], filters["radius"], filters["orderBy"]) !=
            (keyword, city, 30, "relevance") or data["unifiedPagination"]["page"] != page):
        raise ValueError("stepstone_filter_drift")
    # The portal pads its exact results with regional and semantic suggestions.
    return [r for r in data["items"] if r["section"] == "main"], data["meta"]["total"], True


def company(row):
    info = row.get("companyInfo") or {}
    return (row.get("companyName") or info.get("companyNameOverride") or
            (info.get("company") or {}).get("companyName") or "").strip().casefold()


def stepstone_url(value, identity):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.netloc != "www.stepstone.de" or
            not re.fullmatch(r"/stellenangebote--[\w-]+--" + re.escape(identity) + r"-inline[.]html", parsed.path)):
        raise ValueError("stepstone_listing_url_mismatch")
    return "https://www.stepstone.de" + parsed.path


def stepstone_country(html, identity, employer, title):
    """A German website or search region does not establish a German workplace."""
    from bs4 import BeautifulSoup
    countries = set()
    for tag in BeautifulSoup(html, "html.parser").select('script[type="application/ld+json"]'):
        try:
            posting = json.loads(tag.string or "")
            if not isinstance(posting, dict) or posting.get("@type") != "JobPosting":
                continue
            stepstone_url(posting["url"], identity)
            if (posting["hiringOrganization"]["name"].strip().casefold() != employer
                    or posting["title"].strip() != title.strip()):
                continue
            locations = posting["jobLocation"]
            for location in locations if isinstance(locations, list) else [locations]:
                country = location["address"]["addressCountry"]
                countries.add(country.strip().casefold())
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    return "DE" if countries and countries <= {"de", "deu", "germany", "deutschland"} else ""


def detail(get, provider, identity, employer, listing_url=""):
    if provider == "xing":
        job = xing(get, "GetJobDetails", GETJOBDETAILS, {"slug": identity})["job"]
        if (job["__typename"] != "VisibleJob" or job["id"].split(".")[0] != identity
                or company(job) != employer or job["location"]["country"]["countryCode"] != "DE"):
            raise ValueError("xing_detail_not_current_or_out_of_scope")
        desc = job["description"]
        pieces = [desc.get("content") or desc.get("htmlContent") or desc.get("genericDescription")]
        for prefix in ("companyDescription", "responsibility", "skills", "weOffer", "contactInfo"):
            pieces.extend([desc.get(prefix+"Title"), desc.get(prefix+"Content")])
        url, title, location = job["url"], job["title"], job["location"]["city"]
        if not urlsplit(url).path.endswith("-"+identity):
            raise ValueError("xing_detail_slug_changed")
    else:
        url = stepstone_url(listing_url, identity)
        html = get(url, allow_redirects=False).text
        job = app(html, "JobAdContent")
        if (str(job["jobAdId"]) != identity or job["onlineStatus"] != "Online"
                or job["companyCard"]["name"].strip().casefold() != employer or str(job["siteId"]) != "250"):
            raise ValueError("stepstone_detail_not_current_or_out_of_scope")
        title, location = job["jobAdTitle"], job["jobAdLocation"]
        pieces = [v for part in job["textSections"] for v in (part.get("title"), part.get("content"))]
    body = "\n".join(part for part in pieces if part)
    if not title or not location or len(body.strip()) < 150:
        raise ValueError("incomplete_portal_detail")
    return dict(job_id=identity, title=title, location=location, full_description=body, job_detail_url=url,
                country="DE" if provider=="xing" else stepstone_country(html, identity, employer, title),
                company=employer,
                is_listed=True, source_ats=provider, source_token="de", apply_link=url)


def collect(row, get, excluded, add, result, max_pages):
    provider = row["source_platform"]
    employer = row["company_name"].strip().casefold()
    keyword, city = row["portal_keywords"].strip(), row["portal_location"].strip()
    if not keyword or not city or not employer:
        raise ValueError("missing_portal_filters")
    listing = xing_page if provider == "xing" else stepstone_page
    host = "www.xing.com" if provider == "xing" else "www.stepstone.de"
    result.update(method=provider+"_employer_search", limitation="portal_page_cap", closure_allowed=False)
    seen, total = set(), None
    for page in range(1, min(max_pages, 50)+1):
        items, count, exact = listing(get, keyword, city, page)
        if not items or not count or total not in (None, count):
            raise ValueError("empty_or_changed_portal_page")
        total = count
        result["source_reported_count"] = total
        for item in items:
            identity = str(item["id"]).split(".")[0]
            if not identity.isdecimal() or identity in seen:
                raise ValueError("invalid_or_duplicate_portal_id")
            seen.add(identity)
            if provider == "xing" and item["__typename"] != "VisibleJob":
                raise ValueError("hidden_portal_result")
            if company(item) != employer:
                continue
            if excluded(item["title"], item["url"], "portal_listing"):
                continue
            try:
                job = detail(get, provider, identity, employer, item["url"])
                job["company"] = row["company_name"].strip()
                target = urlsplit(job["job_detail_url"])
                if target.scheme != "https" or target.netloc != host:
                    raise ValueError("unexpected_portal_detail_url")
                if not add(job, job, provider+"_current_detail", row["career_url"]):
                    result["details_failed"] += 1
            except (KeyError, ValueError, TypeError):
                result["details_failed"] += 1
        if len(seen) > total:
            raise ValueError("portal_total_mismatch")
        if len(seen) == total:
            result["pagination_complete"] = bool(exact)
            result["limitation"] = "" if exact else "portal_bounded_count"
            break
