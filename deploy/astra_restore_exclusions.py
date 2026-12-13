"""Reinstate the October policy after catalog restore. Default is a rolled-back rehearsal."""
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

POLICY_SHA = "690c0741420d724f3c2e8fab5b9f38ff8e5a82591245a6d0e7a04de46897f89b"
MATCH = """(source_token IN (SELECT company_id FROM employer_acquisition_exclusions)
    OR json_extract(config_json,'$.canonical_company_id') IN
    (SELECT company_id FROM employer_acquisition_exclusions))"""
GUARDS = {
    "job": ("canonical_jobs", "SELECT 1 FROM employer_acquisition_exclusions WHERE company_id=NEW.company_id"),
    "publication": ("acquisition_publication_jobs", """SELECT 1 FROM canonical_jobs j JOIN
        employer_acquisition_exclusions e USING(company_id) WHERE j.canonical_job_id=NEW.canonical_job_id"""),
}


def restore(db, policy, apply=False):
    ids = set(policy["company_ids"])
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = {r[0] for r in db.execute("SELECT company_id FROM employer_acquisition_exclusions")}
        if existing and existing != ids:
            raise ValueError("catalog policy differs")
        if not existing:
            db.executemany("INSERT INTO employer_acquisition_exclusions(company_id,reason,approved_by,created_at) VALUES (?,?,?,?)",
                           [(i, policy["reason"], policy["approved_by"], policy["approved_at"]) for i in sorted(ids)])
        for name, (table, condition) in GUARDS.items():
            trigger = "owner_excluded_employer_" + name + "_insert"
            sql = f"""CREATE TRIGGER {trigger} BEFORE INSERT ON {table} WHEN EXISTS({condition})
                BEGIN SELECT RAISE(ABORT,'employer excluded by owner policy'); END"""
            current = db.execute("SELECT sql FROM sqlite_schema WHERE type='trigger' AND name=?", (trigger,)).fetchone()
            if current and current[0] != sql:
                raise ValueError("unexpected policy trigger")
            if not current:
                db.execute(sql)
        changed = db.execute(f"""UPDATE acquisition_targets SET enabled=0,publication_enabled=0,
            quarantined=1,quarantine_reason='owner_blue_collar_employer_exclusion',quarantined_at=?
            WHERE {MATCH} AND quarantined=0""", (datetime.now(timezone.utc).isoformat(),)).rowcount
        if db.execute(f"SELECT 1 FROM acquisition_targets WHERE {MATCH} AND (enabled OR publication_enabled)").fetchone():
            raise ValueError("enabled quarantined target")
        if not apply:
            db.rollback()
        return changed


if __name__ == "__main__":
    import fcntl
    raw = Path("/etc/runr/employer-exclusions.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != POLICY_SHA:
        raise ValueError("policy revision mismatch")
    with Path("/srv/runr/state/catalog-storage-policy.lock").open("r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        connection = sqlite3.connect("file:/var/lib/runr/customer-candidate-db/backend.sqlite3?mode=rw", uri=True, timeout=30)
        connection.execute("PRAGMA foreign_keys=ON")
        print("targets changed", restore(connection, json.loads(raw), sys.argv[1:] == ["--apply"]))
        print("policy rows", connection.execute("SELECT count(*) FROM employer_acquisition_exclusions").fetchone()[0])
        connection.close()
