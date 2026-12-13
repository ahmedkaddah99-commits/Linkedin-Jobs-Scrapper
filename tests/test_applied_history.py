import pytest

from backend.repositories.application_history import migrate_application_history
from tests import test_backend_api as api
from tests.test_phase_c_personalized_jobs import _seed_catalog


@pytest.fixture
def live_api():
    case = api.BackendApiTests()
    case._testMethodName = "application_history"
    try:
        case.setUp()
        _seed_catalog(case.app)
        yield case
    finally:
        case.doCleanups()


def test_preserved_versions_and_private_tracker_http(live_api):
    case = live_api
    store = case.app.repositories.personalized_jobs_store
    user = case.user
    other = case.app.upsert_user({"email": "second@example.com", "role": "viewer", "display_name": "Second"})
    original = case.access_token
    _, second = case.app.issue_api_token(user_id=other.user_id, name="second")
    for owner in (user, other):
        store.set_disposition(owner.user_id, "job-a", state="applied")
    with store._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM application_job_snapshots").fetchone()[0] == 1
        db.execute("""INSERT INTO job_posting_versions
            SELECT 'v2',canonical_job_id,2,'hash2','New title','Later edit',location,apply_url,
            source_observation_id,payload_json,'2099-01-01' FROM job_posting_versions WHERE version_id='version-job-a'""")
        db.execute("UPDATE canonical_jobs SET lifecycle_state='closed',current_version_id='v2',title='New title' WHERE canonical_job_id='job-a'")
        # Rehearse pre-migration users. Only the version that existed then may be selected.
        db.execute("DELETE FROM application_job_refs")
        migrate_application_history(db)
        assert db.execute("SELECT COUNT(*) FROM application_job_snapshots").fetchone()[0] == 1
    assert store.get_published_job_row("job-a") is None
    status, board = case._request("GET", "/tracker?view=board&explicit_only=true")
    assert status == 200 and len(board["items"]) == 1, board
    item = board["items"][0]
    assert item["source_status"] == "closed" and "full_description" not in item
    review_id = item["review_id"]
    path = "/tracker/" + review_id
    status, result = case._request("PUT", path, {"tracker_status": "offer", "notes": "private"})
    assert status == 200, result
    status, result = case._request("GET", path + "/details")
    assert status == 200, result
    assert result["full_description"] == "operations role"
    assert result["title"] == "Operations Analyst"
    assert result["notes"] == "private"
    assert result["status_history"][0]["to_status"] == "Offer"
    import os
    if os.getenv("RUNR_TEST_TRACKER_BROWSER") == "1":
        import subprocess
        subprocess.run(["node", "tests/astra_tracker.cjs"], check=True, timeout=45,
                       env={**os.environ,"RUNR_TEST_PORT":str(case.port),"RUNR_TEST_TOKEN":original})
    case.access_token = second
    assert case._request("GET", path + "/details")[0] == 404
    assert case._request("DELETE", "/tracker/applied/bulk", {"review_ids": [review_id]})[0] == 404
    assert "private" not in str(case._request("GET", "/tracker"))
    case.access_token = original
    with store._connect() as db:
        db.execute("UPDATE canonical_jobs SET lifecycle_state='active' WHERE canonical_job_id='job-a'")
    assert store.get_published_job_row("job-a")["title"] == "New title"
    assert case._request("GET", path + "/details")[1]["title"] == "Operations Analyst"
    assert case._request("DELETE", "/tracker/applied/bulk", {"review_ids": [review_id]})[0] == 200
    assert case._request("GET", path + "/details")[0] == 404
    with store._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM application_job_refs").fetchone()[0] == 1
        db.execute("DELETE FROM users WHERE user_id=?", (other.user_id,))
        assert db.execute("SELECT COUNT(*) FROM application_job_snapshots").fetchone()[0] == 0


def test_unrecoverable_application_rolls_back(live_api):
    store = live_api.app.repositories.personalized_jobs_store
    with pytest.raises(ValueError, match="No verifiable"):
        store.set_disposition(live_api.user.user_id, "absent", state="applied")
    assert not store.list_dispositions(live_api.user.user_id)


