import runpy
import sqlite3
from pathlib import Path

active_queue = runpy.run_path(str(Path(__file__).parents[1] / 'deploy/vps-observability/e2e.py'))['active_queue']


def test_age_uses_version_creation_and_only_current_active_unfinished_work():
    db = sqlite3.connect(':memory:')
    db.executescript("""
        CREATE TABLE job_enrichment_queue(version_id,state,updated_at);
        CREATE TABLE canonical_jobs(current_version_id,lifecycle_state);
        CREATE TABLE job_posting_versions(version_id,created_at);
        INSERT INTO canonical_jobs VALUES (1,'active'),(2,'closed'),(3,'active'),(4,'active');
        INSERT INTO job_posting_versions VALUES
          (1,'1970-01-01T00:00:02+00:00'),(2,'1970-01-01T00:00:01+00:00'),
          (3,'1970-01-01T00:00:03+00:00'),(4,'1970-01-01T00:00:04+00:00');
        INSERT INTO job_enrichment_queue VALUES
          (1,'pending',''),(2,'pending',''),(3,'review_required',''),(4,'completed',''),(5,'pending','');
    """)
    before = active_queue(db)
    db.execute('UPDATE job_enrichment_queue SET updated_at=current_timestamp')
    assert active_queue(db) == before
    assert {p['labels']['state']: p['value'] for p in before if p['name'].endswith('_seconds')} == {
        'pending': 2, 'review_required': 3,
    }
    assert sum(p['value'] for p in before if p['name'].endswith('_jobs')) == 3
    db.execute("UPDATE canonical_jobs SET lifecycle_state='expired'")
    assert not active_queue(db)

