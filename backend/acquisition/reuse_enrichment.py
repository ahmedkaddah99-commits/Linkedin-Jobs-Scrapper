"""Reuse completed focus output across the listing-visibility hash migration."""

import hashlib
import json
import sqlite3
import time
from datetime import datetime, timezone

from backend.acquisition.employer_focus import scope_reason, publication_reason
from backend.acquisition.job_lifecycle import exclusion_reason
from backend.acquisition.listing_visibility import publication_visibility_reason
from backend.acquisition.quality import stable_content_payload
from backend.acquisition.storage_evidence import restore_catalog_evidence, CatalogEvidenceError
from backend.application.catalog_enrichment import attach_source_metadata
from backend.application.personalized_jobs_intelligence import build_preserved_original_posting
from backend.application.employer_focus_experience import needs_review
from backend.repositories.sqlite_acquisition import _json
from backend.storage.base import ObjectStorageError


def equivalent(row, storage):
    current = json.loads(row["payload_json"])
    if (
        scope_reason(row)
        or publication_visibility_reason(current)
        or exclusion_reason({**current, "first_seen_at": row["first_seen_at"]})
    ):
        return False
    old = json.loads(row["previous_payload"])
    if scope_reason({"title": row["title"], "payload_json": old}) or publication_visibility_reason(old):
        return False
    # Compare hydrated source inputs, not merely the cached plaintext description.
    # Require both the old hash and the current hash to be reproducible.
    before, after = [
        stable_content_payload(restore_catalog_evidence(ref, storage)["payload"]) for ref in (old, current)
    ]
    if before != after or after.get("listing_visibility") != "unknown":
        return False
    before.pop("listing_visibility")
    return all(
        hashlib.sha256(_json(value).encode()).hexdigest() == digest
        for value, digest in ((before, row["previous_hash"]), (after, row["content_hash"]))
    )


def migrate(path, storage, *, filter_sql, description_sql, filter_prompt, limit=50, apply=False):
    if not 1 <= limit <= 100:
        raise ValueError("invalid migration window")
    receipt = dict(checked=0, eligible=0, reused=0, unreadable=0)
    deadline = time.monotonic() + 25
    query = f"""SELECT n.version_id,n.canonical_job_id,n.content_hash,n.title,n.description,n.payload_json,
        j.first_seen_at,v.version_id AS previous_id,v.payload_json AS previous_payload,v.content_hash AS previous_hash,
        n.version_number,n.location AS version_location,n.apply_url,n.created_at AS observation_observed_at,j.canonical_url,
        d.summary_json,d.structured_json,d.provider,d.model,d.prompt_version,d.generated_at,
        f.filters_json,f.model AS filter_model,f.prompt_version AS filter_prompt,f.generated_at AS filter_date
        FROM job_description_intelligence d JOIN job_posting_versions v ON v.version_id=d.version_id
        JOIN job_filter_intelligence f ON f.version_id=v.version_id
        JOIN job_enrichment_queue prev ON prev.version_id=v.version_id
        JOIN canonical_jobs j ON j.canonical_job_id=v.canonical_job_id
        JOIN job_posting_versions n ON j.current_version_id=n.version_id AND n.canonical_job_id=j.canonical_job_id
        JOIN job_enrichment_queue q ON q.version_id=n.version_id AND q.canonical_job_id=j.canonical_job_id
        WHERE j.lifecycle_state='active' AND q.state='pending' AND q.content_hash=n.content_hash
        AND q.error_code IN ('','provider_http_402') AND q.lease_token=''
        AND prev.state='completed' AND prev.error_code='' AND prev.content_hash=v.content_hash
        AND prev.gap_pass_attempted=2 AND v.version_id<>n.version_id AND v.title=n.title
        AND v.description=n.description AND length(n.description)>=80 AND v.location=n.location
        AND v.apply_url=n.apply_url AND d.content_hash=v.content_hash AND f.content_hash=v.content_hash
        AND d.provider='openrouter' AND d.prompt_version='runr_description_nemo_v4' AND f.prompt_version=?
        AND ({filter_sql}) AND ({description_sql})
        AND NOT EXISTS(SELECT 1 FROM job_description_intelligence WHERE version_id=n.version_id)
        AND NOT EXISTS(SELECT 1 FROM job_filter_intelligence WHERE version_id=n.version_id)
        AND NOT EXISTS(SELECT 1 FROM job_availability WHERE canonical_job_id=n.canonical_job_id AND state='deleted')
        AND json_extract(n.payload_json,'$.listing_visibility')='unknown'
        AND json_extract(v.payload_json,'$.listing_visibility') IS NULL"""
    db = sqlite3.connect(
        path.resolve(strict=True).as_uri() + "?mode=" + ("rw" if apply else "ro"), uri=True, timeout=10
    )
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        rows = db.execute(query + " ORDER BY n.created_at DESC LIMIT ?", (filter_prompt, limit)).fetchall()
        for candidate in rows:
            if time.monotonic() >= deadline:
                break
            row = dict(candidate)
            receipt["checked"] += 1
            filters = attach_source_metadata(
                json.loads(row["filters_json"]), {**json.loads(row["payload_json"]), "title": row["title"]}
            )
            prior = row["previous_hash"]
            if needs_review(filters, row["description"]) or publication_reason(
                filters,
                filters_hash=prior,
                description_hash=prior,
                content_hash=prior,
                description_ready=json.loads(row["summary_json"]).get("output_language") == "en",
            ):
                continue
            try:
                if not equivalent(row, storage):
                    continue
            except (CatalogEvidenceError, ObjectStorageError):
                receipt["unreadable"] += 1
                continue
            receipt["eligible"] += 1
            if not apply:
                continue
            with db:
                db.execute("BEGIN IMMEDIATE")
                # The pending state is claimed and completed in one transaction.
                # Any concurrent edit, lease, closure or repair invalidates the read.
                fresh = db.execute(
                    query + " AND n.version_id=? AND v.version_id=?",
                    (filter_prompt, row["version_id"], row["previous_id"]),
                ).fetchone()
                if not fresh or dict(fresh) != row:
                    continue
                stamp = datetime.now(timezone.utc).isoformat()
                identity = (row["version_id"], row["canonical_job_id"], row["content_hash"])
                db.execute(
                    "INSERT INTO job_filter_intelligence VALUES(?,?,?,?,?,?,?)",
                    (
                        *identity,
                        json.dumps(filters, ensure_ascii=False),
                        row["filter_model"],
                        filter_prompt,
                        row["filter_date"],
                    ),
                )
                db.execute(
                    "INSERT INTO job_description_intelligence VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        *identity,
                        row["summary_json"],
                        row["structured_json"],
                        json.dumps(
                            build_preserved_original_posting(
                                {
                                    **row,
                                    "current_version_id": row["version_id"],
                                    "version_payload_json": row["payload_json"],
                                }
                            ),
                            ensure_ascii=False,
                        ),
                        row["provider"],
                        row["model"],
                        row["prompt_version"],
                        row["generated_at"],
                        stamp,
                        stamp,
                    ),
                )
                db.execute(
                    """UPDATE job_enrichment_queue SET state='completed',error_code='',gap_pass_attempted=2,
                            updated_at=? WHERE version_id=? AND state='pending'""",
                    (stamp, row["version_id"]),
                )
            receipt["reused"] += 1
    finally:
        db.close()
    return receipt
