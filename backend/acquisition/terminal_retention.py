"""Release expired and closed job bodies without resetting source ordering."""

from datetime import datetime, timedelta, timezone
import sqlite3

from backend.acquisition.catalog_storage_policy import catalog_lock
from backend.acquisition.storage_retention import _TERMINAL, _REPLAY_ACTIVE


def release_terminal_jobs(path, *, apply=False, now=None, limit=500):
    if not 1 <= limit <= 1000:
        raise ValueError("invalid terminal retention batch")
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=1)).isoformat()
    result = dict(eligible=0, released=0, logical_bytes=0)
    with catalog_lock(exclusive=True), sqlite3.connect(path, timeout=30) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        if db.execute(_REPLAY_ACTIVE).fetchone():
            return dict(result, held="reprocessing")
        # Before the release fix, the projection trigger recreated pending
        # work after the version disappeared. Never touch published rows.
        if apply:
            result["empty_pending_removed"] = db.execute("""
                DELETE FROM acquisition_publication_queue WHERE canonical_job_id IN (
                    SELECT q.canonical_job_id FROM acquisition_publication_queue q
                    JOIN canonical_jobs j USING(canonical_job_id)
                    WHERE q.status='pending' AND q.version_id='' AND j.current_version_id=''
                    AND j.lifecycle_state IN ('closed','expired')
                    AND NOT EXISTS (SELECT 1 FROM acquisition_publication_jobs a
                                    WHERE a.canonical_job_id=j.canonical_job_id)
                    LIMIT ?)""", (limit,)).rowcount
        db.execute("CREATE TEMP TABLE candidates(id TEXT PRIMARY KEY) WITHOUT ROWID")
        db.execute(
            """INSERT INTO candidates SELECT canonical_job_id FROM canonical_jobs
            WHERE lifecycle_state IN ('closed','expired') AND current_version_id!=''
            AND last_seen_at<? AND last_seen_at!='' AND updated_at!=''
            AND CASE WHEN lifecycle_state='closed' AND closed_at!='' THEN closed_at ELSE updated_at END<?""",
            (cutoff, cutoff),
        )
        # A publication includes its rollback membership. Non-rule intelligence
        # and all customer references remain recoverable with their source.
        for table, condition in (
            ("application_job_refs", "1"),
            ("job_applicant_snapshots", "1"),
            ("personalized_job_dispositions", "1"),
            ("personalized_job_events", "1"),
            ("personalized_job_evaluations", "1"),
            ("job_intelligence_cache", "1"),
            ("admin_job_review_decisions", "1"),
            ("acquisition_publication_jobs", "1"),
            ("published_job_network_discovery", "1"),
            ("acquisition_ingest_staging", "1"),
            ("job_description_intelligence", "provider NOT IN ('runr_rules','deterministic_grounded')"),
            ("job_enrichment_queue", "state NOT IN ('inactive','superseded','completed','rejected','cancelled')"),
            ("acquisition_publication_queue", "status NOT IN ('inactive','rejected','superseded')"),
        ):
            db.execute(f"DELETE FROM candidates WHERE id IN (SELECT canonical_job_id FROM {table} WHERE {condition})")
        db.execute(
            f"""DELETE FROM candidates WHERE id IN (
            SELECT canonical_job_id FROM job_source_observations WHERE
            cycle_id IN (SELECT cycle_id FROM acquisition_cycles WHERE status NOT IN {_TERMINAL})
            OR observed_at>=? OR observation_id IN (
                SELECT source_observation_id FROM company_identity_evidence
                UNION SELECT source_observation_id FROM company_link_candidates
                UNION SELECT observation_id FROM acquisition_ingest_staging))""",
            (cutoff,),
        )
        db.execute("""DELETE FROM candidates WHERE id IN (SELECT resolved_canonical_job_id
            FROM acquisition_ingest_staging)""")
        db.execute("CREATE TEMP TABLE links(ref TEXT PRIMARY KEY, job TEXT) WITHOUT ROWID")
        for table, column in [("job_source_observations", "observation_id"), ("job_posting_versions", "version_id")]:
            db.execute(
                f"INSERT INTO links SELECT {column},canonical_job_id FROM {table} WHERE canonical_job_id IN candidates"
            )
        # Some owner/workspace records only identify a version inside JSON.
        db.execute("INSERT INTO links SELECT id,id FROM candidates")
        for (table,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall():
            if table.startswith(
                (
                    "acquisition_",
                    "canonical_",
                    "company_",
                    "job_source_",
                    "job_posting_",
                    "job_filter_",
                    "profile_job_",
                    "job_description_",
                    "job_enrichment_",
                    "job_availability",
                )
            ):
                continue
            for column in db.execute(f'PRAGMA table_info("{table}")').fetchall():
                name = column[1]
                if name in (
                    "version_id",
                    "job_version_id",
                    "canonical_job_id",
                    "source_observation_id",
                    "observation_id",
                ):
                    db.execute(
                        f'DELETE FROM candidates WHERE id IN (SELECT job FROM "{table}" JOIN links ON "{name}"=links.ref)'
                    )
                if name.endswith("_json") or (table, name) == ("application_job_snapshots", "details"):
                    db.execute(f"""DELETE FROM candidates WHERE id IN (
                        SELECT links.job FROM "{table}" r, json_tree(CASE WHEN json_valid(r."{name}")
                        THEN r."{name}" ELSE '{{}}' END) j JOIN links ON j.value=links.ref WHERE j.type='text')""")
        result["eligible"] = db.execute("SELECT count(*) FROM candidates").fetchone()[0]
        if not result["eligible"]:
            return result
        db.execute("DELETE FROM candidates WHERE id NOT IN (SELECT id FROM candidates ORDER BY id LIMIT ?)", (limit,))
        db.execute("CREATE TEMP TABLE obs(id TEXT PRIMARY KEY) WITHOUT ROWID")
        db.execute(
            "INSERT INTO obs SELECT observation_id FROM job_source_observations WHERE canonical_job_id IN candidates"
        )
        result["body_bytes"] = db.execute("""SELECT coalesce(sum(length(cast(description AS blob))
            +length(cast(payload_json AS blob))),0) FROM job_posting_versions WHERE canonical_job_id IN candidates""").fetchone()[0]
        if not apply:
            return result
        guards = []
        for name in ("trg_job_posting_versions_immutable_delete", "trg_job_source_observations_immutable_update"):
            guard = db.execute("SELECT sql FROM sqlite_schema WHERE type='trigger' AND name=?", (name,)).fetchone()
            if not guard:
                raise RuntimeError("missing immutability guard")
            guards.append(guard[0])
            db.execute("DROP TRIGGER " + name)
        db.execute(
            "DELETE FROM profile_job_fact_queue WHERE version_id IN (SELECT version_id FROM job_posting_versions WHERE canonical_job_id IN candidates)"
        )
        for table in (
            "acquisition_version_quality",
            "profile_job_facts",
            "job_filter_roles",
            "job_filter_intelligence",
            "job_description_intelligence",
            "job_enrichment_queue",
            "acquisition_publication_queue",
            "acquisition_quality_events",
            "job_posting_versions",
        ):
            db.execute(f"DELETE FROM {table} WHERE canonical_job_id IN candidates")
        db.execute("DELETE FROM acquisition_rule_outputs WHERE source_observation_id IN obs AND entity_kind='job'")
        db.execute("DELETE FROM acquisition_field_provenance WHERE source_observation_id IN obs AND entity_kind='job'")
        # A company URL occurrence may still reference the observation ID.
        # Keep identity, dates and hashes only. Reuse requires a current version.
        db.execute("""UPDATE job_source_observations SET payload_json='{}',raw_payload_json='{}',
            quality_warnings_json='[]',active=0 WHERE observation_id IN obs""")
        result["released"] = db.execute(
            "UPDATE canonical_jobs SET current_version_id='' WHERE canonical_job_id IN candidates"
        ).rowcount
        # Clearing current_version_id fires publication_recovery_changed.
        # A newer observation will enqueue its own nonempty version.
        db.execute("DELETE FROM acquisition_publication_queue WHERE canonical_job_id IN candidates AND version_id=''")
        for guard in guards:
            db.execute(guard)
        result["logical_bytes"] = result["body_bytes"]
    return result
