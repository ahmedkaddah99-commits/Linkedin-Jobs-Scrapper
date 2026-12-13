"""Run from release root via .venv/bin/python -m deploy.astra_migrate."""
import json
import sqlite3
import sys
from pathlib import Path

from backend.database.connection import DatabaseConnection
from backend.database.migrations import run_migrations
from backend.repositories.sqlite_migrations import MIGRATIONS


ADDITIONS = ["083_c6_publication_reconciliation", "084_application_history"]


def migrate(raw, action):
    raw.row_factory = sqlite3.Row
    db = DatabaseConnection(raw, backend="sqlite")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        if [m.migration_id for m in MIGRATIONS[-2:]] != ADDITIONS:
            raise RuntimeError("Unexpected registry head")
        current = [r[0] for r in db.execute("SELECT migration_id FROM schema_migrations ORDER BY migration_id")]
        previous = [m.migration_id for m in MIGRATIONS[:-2]]
        if action == "rollback":
            if current == previous:
                raw.rollback()
                return {"head": previous[-1]}
            if current != previous + ADDITIONS:
                raise RuntimeError("Refusing rollback across another migration")
            sql = db.execute("SELECT prior_sql FROM astra_083_rollback WHERE id=1").fetchone()[0]
            for trigger in ("publication_recovery_changed", "availability_reobserved", "publication_enrichment_ready"):
                db.execute("DROP TRIGGER " + trigger)
            db.execute(sql)
            db.execute("DROP TABLE astra_083_rollback")
            # Leave pending reevaluations and private snapshots intact, including writes after promotion.
            db.execute("DELETE FROM schema_migrations WHERE migration_id IN (?,?)", ADDITIONS)
            raw.commit()
            return {"head": previous[-1], "snapshot_tables_retained": True}
        if current != previous:
            raise RuntimeError("Expected the complete, unchanged 082 baseline")
        prior = db.execute("SELECT sql FROM sqlite_master WHERE name='publication_recovery_changed'").fetchone()[0]
        db.execute("CREATE TABLE astra_083_rollback(id INTEGER PRIMARY KEY, prior_sql TEXT NOT NULL)")
        db.execute("INSERT INTO astra_083_rollback VALUES(1,?)", (prior,))
        if run_migrations(db, MIGRATIONS) != ADDITIONS:
            raise RuntimeError("Migration discrepancy")
        counts = {}
        for row in db.execute("""SELECT r.kind,r.digest,s.details FROM application_job_refs r
                                 LEFT JOIN application_job_snapshots s USING(digest)"""):
            import hashlib
            if not row[2] or hashlib.sha256(row[2].encode()).hexdigest() != row[1]:
                raise RuntimeError("Unverified application content")
            item = json.loads(row[2])
            if not all(item.get(field) for field in ("title", "company", "location", "full_description", "apply_link")):
                raise RuntimeError("Incomplete application backfill")
            counts[row[0]] = counts.get(row[0], 0) + 1
        if not raw.in_transaction:
            raise RuntimeError("Lost transaction")
        if action == "apply":
            raw.commit()
        else:
            raw.rollback()
        return {"action": action, "applications": counts, "migrations": ADDITIONS}
    except BaseException:
        raw.rollback()
        raise


if __name__ == "__main__":
    action, path = sys.argv[1:]
    if action not in {"check", "apply", "rollback"}:
        raise SystemExit("Use check, apply or rollback")
    db = sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=rw", uri=True, timeout=10)
    try:
        print(json.dumps(migrate(db, action)))
    finally:
        db.close()

