import sqlite3
from datetime import datetime, timezone

import pytest

from backend.acquisition.terminal_retention import release_terminal_jobs
from backend.acquisition.catalog_storage_policy import referenced_evidence
from tests.test_catalog_storage_writers import _store, _snapshot

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


@pytest.mark.parametrize("state", ["expired", "closed"])
def test_terminal_release_preserves_order_and_reopens(tmp_path, monkeypatch, state):
    store = _store(tmp_path, monkeypatch)
    store.ingest_snapshots_bulk([_snapshot()])
    path = tmp_path / "catalog.db"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE canonical_jobs SET lifecycle_state=?,updated_at=last_seen_at", (state,))
        db.execute("UPDATE job_enrichment_queue SET state='inactive'")
        db.execute("UPDATE acquisition_publication_queue SET status='inactive'")
        assert referenced_evidence(db)
        db.execute("CREATE TABLE owner_document(details_json TEXT)")
        db.execute("INSERT INTO owner_document SELECT json_array(current_version_id) FROM canonical_jobs")
    assert release_terminal_jobs(path, apply=True, now=NOW)["released"] == 0
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM owner_document")
    assert release_terminal_jobs(path, now=NOW)["eligible"] == 1
    assert release_terminal_jobs(path, apply=True, now=NOW)["released"] == 1
    assert release_terminal_jobs(path, apply=True, now=NOW)["released"] == 0
    with sqlite3.connect(path) as db:
        assert not db.execute("SELECT 1 FROM acquisition_publication_queue").fetchone()
        assert not referenced_evidence(db)
        assert not db.execute("SELECT 1 FROM job_posting_versions").fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE job_source_observations SET payload_json='{}'")
        db.execute("INSERT INTO acquisition_publication_queue(canonical_job_id) SELECT canonical_job_id FROM canonical_jobs")
    assert release_terminal_jobs(path, apply=True, now=NOW)["empty_pending_removed"] == 1
    late = _snapshot("late")
    late["observed_at"] = "2026-10-07T12:00:00+00:00"
    store.ingest_snapshots_bulk([late])
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT lifecycle_state,current_version_id FROM canonical_jobs").fetchone() == (state, "")
    new = _snapshot("reopen")
    new["observed_at"] = "2026-12-14T12:00:00+00:00"
    store.ingest_snapshots_bulk([new])
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT status FROM acquisition_publication_queue WHERE version_id!=''").fetchone()==('pending',)
        assert db.execute(
            "SELECT description FROM canonical_jobs j JOIN job_posting_versions v ON j.current_version_id=v.version_id WHERE j.lifecycle_state='active'"
        ).fetchall() == [("Build Python systems",)]
        assert referenced_evidence(db)
