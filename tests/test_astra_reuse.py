import hashlib
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from backend.acquisition.employer_focus import SCOPE_VERSION
from backend.acquisition.quality import stable_content_payload
from backend.acquisition.reuse_enrichment import migrate
from backend.acquisition.storage_evidence import archive_catalog_evidence
from backend.repositories.sqlite_acquisition import _json
from backend.storage.local import LocalObjectStorage
from scripts.process_catalog_enrichment import FILTER_ACCEPTABLE_SQL, DESCRIPTION_ACCEPTABLE_SQL, FILTER_PROMPT
from tests.test_catalog_storage_writers import _store


@pytest.mark.parametrize("case", ["exact", "changed", "hidden", "leased", "closed", "rollback"])
def test_reuse_requires_both_evidence_hashes_and_current_unclaimed_work(tmp_path, monkeypatch, case):
    _store(tmp_path, monkeypatch)
    dbpath = tmp_path / "catalog.db"
    storage = LocalObjectStorage(tmp_path / "objects")
    stamp = datetime.now(timezone.utc).isoformat()
    title = "Business Development Analyst"
    description = "Responsible for customer relationships and strategic sales planning. " * 3
    with sqlite3.connect(dbpath) as db:
        db.execute(
            """INSERT INTO canonical_jobs(canonical_job_id,company_id,identity_key,title,first_seen_at,last_seen_at,current_version_id,created_at,updated_at)
                   VALUES('job','company','identity',?,?,?,'new',?,?)""",
            (title, stamp, stamp, stamp, stamp),
        )
        for index, name in enumerate(("old", "new"), 1):
            payload = dict(
                title=title, country="DE", description=description, employer_focus={"scope_version": SCOPE_VERSION}
            )
            if name == "new":
                payload["listing_visibility"] = "hidden" if case == "hidden" else "unknown"
                if case == "changed":
                    payload["employment_type"] = "part_time"
            stable = stable_content_payload(payload)
            if name == "old":
                stable.pop("listing_visibility")
            digest = hashlib.sha256(_json(stable).encode()).hexdigest()
            payload.update(archive_catalog_evidence(payload, storage=storage))
            db.execute(
                """INSERT INTO job_posting_versions(version_id,canonical_job_id,version_number,content_hash,title,description,source_observation_id,payload_json,created_at)
                VALUES(?,'job',?,?,?,?,'obs',?,?)""",
                (name, index, digest, title, description, json.dumps(payload), stamp),
            )
            db.execute(
                """INSERT OR REPLACE INTO job_enrichment_queue(version_id,canonical_job_id,content_hash,state,gap_pass_attempted,updated_at)
                VALUES(?,'job',?,?,2,?)""",
                (name, digest, "completed" if name == "old" else "pending", stamp),
            )
            if name == "old":
                db.execute(
                    "INSERT INTO job_filter_intelligence VALUES('old','job',?,?,'nemo',?,?)",
                    (digest, json.dumps(dict(roles=["Customer Success"], collar="white")), FILTER_PROMPT, stamp),
                )
                db.execute(
                    """INSERT INTO job_description_intelligence VALUES('old','job',?,?,'{}','{}','openrouter','nemo','runr_description_nemo_v4',?,?,?)""",
                    (digest, json.dumps(dict(output_language="en", overview=description)), stamp, stamp, stamp),
                )
        if case == "leased":
            db.execute("UPDATE job_enrichment_queue SET state='processing',lease_token='other' WHERE version_id='new'")
        if case == "closed":
            db.execute("UPDATE canonical_jobs SET lifecycle_state='closed'")
        if case == "rollback":
            db.execute(
                "CREATE TRIGGER stop BEFORE INSERT ON job_description_intelligence BEGIN SELECT RAISE(ABORT,'stop'); END"
            )

    def run():
        return migrate(
            dbpath,
            storage,
            filter_sql=FILTER_ACCEPTABLE_SQL,
            description_sql=DESCRIPTION_ACCEPTABLE_SQL,
            filter_prompt=FILTER_PROMPT,
            apply=True,
        )

    if case == "rollback":
        with pytest.raises(sqlite3.IntegrityError):
            run()
    else:
        assert run()["reused"] == int(case == "exact")
        assert run()["reused"] == 0
    with sqlite3.connect(dbpath) as db:
        if case == "exact":
            original = json.loads(
                db.execute("SELECT original_json FROM job_description_intelligence WHERE version_id='new'").fetchone()[
                    0
                ]
            )
            assert (original["version_id"], original["content_hash"], original["description"]) == (
                "new",
                digest,
                description,
            )
        for table in ("job_description_intelligence", "job_filter_intelligence"):
            assert db.execute(
                f"SELECT count(*) FROM {table} WHERE version_id='new' AND content_hash=?", (digest,)
            ).fetchone()[0] == int(case == "exact")
        assert db.execute("SELECT state='completed' FROM job_enrichment_queue WHERE version_id='new'").fetchone()[
            0
        ] == int(case == "exact")
