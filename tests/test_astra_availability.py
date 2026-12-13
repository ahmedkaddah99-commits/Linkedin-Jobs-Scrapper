import pytest
from backend.acquisition.job_availability import assess_response, next_state

URL = "https://example.org/jobs/123"


@pytest.mark.parametrize("status,final,text", [
    (404, URL, "Access denied"),
    (410, "https://example.org/jobs", "not found"),
    (200, URL, "company information " * 20),
    (200, URL + "4", "This job has expired"),
    (429, URL, "This job has expired"),
    (403, URL, "not found"),
])
def test_ambiguous_never_deletes(status, final, text):
    previous = {"last_success_at": "yesterday"}
    for _ in range(3):
        evidence = assess_response(URL, final, status, text, "Analyst", calibrated=True)
        previous = next_state(previous, evidence)
        assert previous["state"] == "unverified"


def test_repeated_exact_gone_then_reopen():
    previous = {"last_success_at": "yesterday"}
    for expected in ["unverified", "deleted"]:
        previous = next_state(previous, assess_response(URL, URL, 410, "", "Analyst", calibrated=True))
        assert previous["state"] == expected
    assert next_state(previous, assess_response(URL, URL, 429, "", "Analyst"))["state"] == "deleted"
    html = '<h1>Analyst</h1><div class="job-description">' + "Actual responsibilities " * 8 + "</div>"
    assert next_state(previous, assess_response(URL, URL, 200, html, "Analyst"))["state"] == "active"


def test_legacy_missing_content_is_not_closure_proof():
    old = dict(state='deleted',last_success_at='yesterday',reason='calibrated_job_content_missing',
               deletion_evidence={'reason':'calibrated_job_content_missing'})
    assert next_state(old,assess_response(URL,URL,429,'','Analyst'))['state']=='unverified'
