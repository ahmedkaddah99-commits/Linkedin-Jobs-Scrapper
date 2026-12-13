from types import SimpleNamespace
import json

import pytest

from backend.acquisition import employer_portals as portals
from scripts.workbook_employer_dry_run import collect


def row(provider):
    return dict(company_name="Acme", rank="1", batch="default", career_url="https://example.org",
                scope_notes="", source_platform=provider, portal_keywords="Software",
                portal_location="Berlin", api_endpoint="")


def test_xing_rejects_repeated_pages_and_preserves_partial(tmp_path):
    pages = []
    job = dict(id="1.hash", title="Developer", url="https://www.xing.com/jobs/dev-1",
               companyInfo={"companyNameOverride": "ACME"}, __typename="VisibleJob",
               location={"city": "Berlin", "country": {"countryCode": "DE"}},
               description={"weOfferTitle": "Benefits", "weOfferContent": "Pension " * 30})

    def request(url, json, **kw):
        if json["operationName"] == "GetJobDetails":
            return SimpleNamespace(json=lambda: {"data": {"job": job}})
        variables = json["variables"]
        pages.append(variables["offset"])
        search = dict(searchQuery={"body": variables["query"]}, collection=[{"jobDetail": job}],
                      boundedTotal={"total": 2, "countType": "EXACT"})
        return SimpleNamespace(json=lambda: {"data": {"jobSearchByQuery": search}})

    result, jobs = collect(row("xing"), SimpleNamespace(request=request), tmp_path)
    assert result["status"] == "partial" and result["closure_allowed"] is False
    assert pages == [0, 20] and len(jobs) == 1
    assert jobs[0]["country"]=="DE" and jobs[0]["employer_match"]=="exact_name"
    assert jobs[0]["is_listed"] is True and "Benefits" in jobs[0]["description"]


@pytest.mark.parametrize("online", ["Online", "Offline", None])
def test_stepstone_only_exact_scope_and_online_detail(tmp_path, online):
    calls = []

    def request(url, **kw):
        calls.append(url)
        if "inline.html" in url:
            job = dict(onlineStatus=online, jobAdId="1", siteId=250, companyCard={"name": "Acme"},
                       jobAdTitle="Developer", jobAdLocation="Berlin",
                       textSections=[dict(title="Tasks", content="Product development " * 15)])
            return SimpleNamespace(text="window.__PRELOADED_STATE__.JobAdContent = { props: "+json.dumps(job)+" }")
        scope = dict(what="Software", where="Berlin", radius=30, orderBy="relevance")
        items = [dict(id="1", title="Developer", url="https://www.stepstone.de/stellenangebote--Developer--1-inline.html?rltr=1",
                      companyName="ACME", section="main"),
                 dict(id="2", section="main", companyName="Outside employer"),
                 dict(id="3", section="semantic", companyName="ACME")]
        search = dict(categorization=scope, meta={"total": 2}, items=items, unifiedPagination={"page": 1})
        return SimpleNamespace(text='window.__PRELOADED_STATE__["app-unifiedResultlist"] = '
                               + json.dumps({"searchResults": search}))

    result, jobs = collect(row("stepstone"), SimpleNamespace(request=request), tmp_path)
    assert len(calls) == 2 and "radius=30" in calls[0]
    assert calls[1].endswith("Developer--1-inline.html")
    assert bool(jobs) == (online == "Online")
    if jobs:
        assert jobs[0]["country"] == ""
    assert (result["status"] == "complete") == (online == "Online")


def test_portal_filter_change_fails():
    payload = {"searchQuery": {"body": {"keywords": "changed"}}}
    request = lambda *a, **k: SimpleNamespace(json=lambda: {"data": {"jobSearchByQuery": payload}})
    with pytest.raises(ValueError, match="filter_drift"):
        portals.xing_page(request, "Software", "Berlin", 1)


@pytest.mark.parametrize("code,identifier,organization,expected", [
    ("de","1","Acme","DE"), ("DE","2","Acme",""), ("DE","1","Other",""), ("AT","1","Acme","")])
def test_stepstone_country_requires_matching_job_posting(code, identifier, organization, expected):
    posting = {"@type":"JobPosting", "hiringOrganization":{"name":organization}, "title":"Developer",
               "url":f"https://www.stepstone.de/stellenangebote--Developer--{identifier}-inline.html",
               "jobLocation":{"address":{"addressCountry":code}}}
    html = '<script type="application/ld+json">'+json.dumps(posting)+'</script>'
    assert portals.stepstone_country(html, "1", "acme", "Developer") == expected


@pytest.mark.parametrize("target", [
    "https://www.stepstone.de/stellenangebote--Developer--2-inline.html",
    "http://www.stepstone.de/stellenangebote--Developer--1-inline.html",
    "https://outside.test/stellenangebote--Developer--1-inline.html",
    "https://www.stepstone.de/jobs/1"])
def test_stepstone_rejects_mismatched_detail_before_dispatch(target):
    with pytest.raises(ValueError, match="listing_url_mismatch"):
        portals.detail(lambda *a, **kw: pytest.fail("unexpected request"), "stepstone", "1", "acme", target)
