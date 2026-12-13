"""Immutable vacancy content. Status, notes and documents stay with their owner."""
from __future__ import annotations

import hashlib
import json


def _values(row):
    return tuple(row[i] for i in range(len(row)))


def _pin(connection, owner, kind, key, date, details, *, version="", catalog_id=""):
    payload = json.dumps(details, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    connection.execute(
        "INSERT INTO application_job_snapshots(digest,details) VALUES(?,?) ON CONFLICT DO NOTHING",
        (digest, payload),
    )
    connection.execute(
        """INSERT INTO application_job_refs
        (user_id,kind,application_id,applied_at,canonical_job_id,version_id,digest)
        VALUES(?,?,?,?,?,?,?)""",
        (owner, kind, key, date, catalog_id, version, digest),
    )


def _exists(connection, owner, kind, key):
    return connection.execute(
        "SELECT 1 FROM application_job_refs WHERE user_id=? AND kind=? AND application_id=?",
        (owner, kind, key),
    ).fetchone() is not None


def pin_catalog(connection, owner, key, date, *, historical=False):
    if _exists(connection, owner, "catalog", key):
        return
    version_filter = ("julianday(v.created_at)<=julianday(?)" if historical
                      else "v.version_id=j.current_version_id")
    row = connection.execute(
        f"""SELECT v.version_id,v.title,c.canonical_name,v.location,v.description,
                   v.apply_url,j.canonical_url,j.first_seen_at,v.created_at
            FROM canonical_jobs j JOIN job_posting_versions v USING(canonical_job_id)
            JOIN canonical_companies c ON c.company_id=j.company_id
            WHERE j.canonical_job_id=? AND {version_filter}
            ORDER BY v.version_number DESC LIMIT 1""",
        (key, date) if historical else (key,),
    ).fetchone()
    if row:
        version, title, company, location, description, apply, source, posted, created = _values(row)
    else:
        external = connection.execute(
            "SELECT row_json,source_url,created_at FROM external_jobs WHERE user_id=? AND job_id=? "
            "AND julianday(updated_at)<=julianday(?)", (owner, key, date),
        ).fetchone()
        if external is None:
            raise ValueError(f"No verifiable applied job version for {key}")
        raw, source, created = _values(external)
        job = json.loads(raw)
        version = job.get("current_version_id", "")
        title, company, location = (job.get(field, "") for field in ("title", "company", "location"))
        description = job.get("external_description") or job.get("description")
        apply, posted = job.get("apply_url"), job.get("first_seen_at")
    if not (title and company and str(description or "").strip() and (source or apply)):
        raise ValueError(f"Applied job content is incomplete for {key}")
    _pin(connection, owner, "catalog", key, date, {
        "title": title, "company": company, "location": location or "",
        "full_description": description, "source_url": source or "",
        "apply_link": apply or source, "first_seen_at": posted or "", "version_date": created,
    }, version=version, catalog_id=key)


def pin_review(connection, review_id):
    review = connection.execute(
        """SELECT s.user_id,r.run_id,r.job_id,r.payload_json,r.updated_at
           FROM reviews r JOIN runs s ON r.run_id=s.id JOIN users u ON u.user_id=s.user_id
           WHERE r.review_id=?""", (review_id,),
    ).fetchone()
    if not review:
        return
    owner, run_id, job_id, raw, date = _values(review)
    metadata = json.loads(raw).get("metadata") or {}
    if metadata.get("applied_history_hidden"):
        connection.execute("DELETE FROM application_job_refs WHERE user_id=? AND kind='review' AND application_id=?",
                           (owner, review_id))
        return
    if _exists(connection, owner, "review", review_id):
        return
    status = metadata.get("tracker_status")
    if status in (None, "", "unknown", "not_applied") and not metadata.get("email_confirmed"):
        return
    row = connection.execute(
        """SELECT title,company,location_raw,link,source_url,apply_link,description_text,payload_json
           FROM run_jobs WHERE run_id=? AND job_id=? ORDER BY length(description_text) DESC LIMIT 1""",
        (run_id, job_id),
    ).fetchone()
    if not row:
        raise ValueError(f"Missing application job for {review_id}")
    title, company, location, link, source, apply, description, payload = _values(row)
    job = json.loads(payload)
    description = max((description or "", job.get("full_description") or "", job.get("description") or ""), key=len)
    # Legacy manual applications may have only a subset. Never substitute another vacancy.
    _pin(connection, owner, "review", review_id,
         metadata.get("application_date") or metadata.get("applied_at") or date, {
             "title": title, "company": company, "location": location, "full_description": description,
             "source_url": source or link, "apply_link": apply or link or source,
             "first_seen_at": job.get("collected_at_utc", ""),
         }, catalog_id=job.get("canonical_job_id") or "")


def migrate_application_history(connection):
    # Use individual statements so the surrounding migration transaction owns every pin.
    connection.execute("""CREATE TABLE IF NOT EXISTS application_job_snapshots(
        digest TEXT PRIMARY KEY, details TEXT NOT NULL CHECK(json_valid(details)))""")
    connection.execute("""CREATE TABLE IF NOT EXISTS application_job_refs(
        user_id TEXT NOT NULL,kind TEXT NOT NULL,application_id TEXT NOT NULL,applied_at TEXT NOT NULL,
        canonical_job_id TEXT NOT NULL,version_id TEXT NOT NULL,
        digest TEXT NOT NULL REFERENCES application_job_snapshots(digest),
        PRIMARY KEY(user_id,kind,application_id))""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_application_refs_digest ON application_job_refs(digest)")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS application_snapshot_gc AFTER DELETE ON application_job_refs
        BEGIN DELETE FROM application_job_snapshots WHERE digest=OLD.digest
        AND NOT EXISTS(SELECT 1 FROM application_job_refs WHERE digest=OLD.digest); END""")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS application_snapshot_immutable BEFORE UPDATE ON application_job_snapshots
        BEGIN SELECT RAISE(ABORT,'Immutable application snapshot'); END""")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS application_account_gc AFTER DELETE ON users
        BEGIN DELETE FROM application_job_refs WHERE user_id=OLD.user_id;
        DELETE FROM personalized_job_dispositions WHERE user_id=OLD.user_id; END""")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS application_review_gc AFTER DELETE ON reviews
        BEGIN DELETE FROM application_job_refs WHERE kind='review' AND application_id=OLD.review_id; END""")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS application_disposition_gc AFTER DELETE ON personalized_job_dispositions
        BEGIN DELETE FROM application_job_refs WHERE user_id=OLD.user_id
        AND kind='catalog' AND application_id=OLD.canonical_job_id; END""")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS application_tracker_gc AFTER UPDATE OF payload_json ON users
        WHEN instr(NEW.payload_json,'applied_history_hidden') > 0
        BEGIN
        DELETE FROM personalized_job_dispositions WHERE user_id=NEW.user_id AND canonical_job_id IN (
            SELECT json_extract(value,'$.canonical_job_id')
            FROM json_each(NEW.payload_json,'$.metadata.external_tracker_applications')
            WHERE json_extract(value,'$.applied_history_hidden')=1
            AND json_extract(value,'$.source')='personalized_jobs');
        END""")
    for disposition in connection.execute(
        """SELECT d.user_id,d.canonical_job_id,coalesce(nullif(d.applied_at,''),d.updated_at)
           FROM personalized_job_dispositions d JOIN users u USING(user_id)
           WHERE (d.applied_at<>'' OR d.state='applied')
           AND NOT EXISTS (SELECT 1 FROM json_each(u.payload_json,'$.metadata.external_tracker_applications') e
             WHERE json_extract(e.value,'$.canonical_job_id')=d.canonical_job_id
             AND json_extract(e.value,'$.applied_history_hidden')=1)"""
    ).fetchall():
        pin_catalog(connection, *_values(disposition), historical=True)
    for review in connection.execute(
        """SELECT review_id FROM reviews WHERE json_extract(payload_json,'$.metadata.tracker_status') IS NOT NULL
           OR json_extract(payload_json,'$.metadata.email_confirmed')=1"""
    ).fetchall():
        pin_review(connection, review[0])

