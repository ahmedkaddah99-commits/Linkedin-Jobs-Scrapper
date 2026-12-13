"""Bounded producer job expiry under existing collector/publisher locks."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.acquisition.job_lifecycle import exclusion_reason
from backend.application.catalog_job_filters import profession_override


def terminal_diagnostics(db, cutoff, *, apply, limit=20000):
    """Old completed runs have no accepted import to replay. Retain the schedule."""
    expired="""SELECT run_id FROM runs WHERE status IN ('FINISHED','FAILED','PARTIAL')
        AND date(finished_at)<date(?) AND run_id NOT IN
        (SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 2)"""
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    if 'runs' not in tables:return {}
    result={}
    with db:
        for table in ('search_cards','detail_attempts','detail_queue','search_pages'):
            if table not in tables:continue
            clause=f'run_id IN ({expired})'
            if table!='search_pages':
                clause+=f' AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.linkedin_job_id={table}.linkedin_job_id)'
            if table=='detail_queue':
                clause+=" AND status IN ('DONE','QUARANTINED','RETRY','TRANSFERRED')"
            batch=f'SELECT rowid FROM {table} WHERE {clause} LIMIT ?'
            if table=='detail_queue':
                result['expired_detail_retries']=db.execute(f"SELECT count(*) FROM detail_queue WHERE status='RETRY' AND rowid IN ({batch})",(cutoff,limit)).fetchone()[0]
            result[table]=db.execute(f'SELECT count(*) FROM ({batch})',(cutoff,limit)).fetchone()[0]
            if apply:
                db.execute(f'DELETE FROM {table} WHERE rowid IN ({batch})',(cutoff,limit))
    return result


def maintain(path, source, *, apply=False, batch_size=500, max_seconds=60, now=None):
    if source not in ('linkedin','employer') or not 1 <= batch_size <= 1000 or max_seconds <= 0:
        raise ValueError('invalid producer maintenance bounds')
    key, field = ('linkedin_job_id','job_json') if source == 'linkedin' else ('source_key','payload_json')
    current = now or datetime.now(timezone.utc)
    result = dict(source=source,apply=apply,scanned=0,removed=0,candidates=0,pass_complete=False)
    db = sqlite3.connect('file:'+str(Path(path).resolve())+'?mode=rw', uri=True, timeout=30)
    db.execute('PRAGMA foreign_keys=ON')
    # Producer payloads are large. Keep SQLite's page cache and temporary JSON
    # work off the process heap so this maintenance job stays small on the VPS.
    db.execute('PRAGMA cache_size=-4096')
    db.execute('PRAGMA temp_store=FILE')
    db.execute('PRAGMA mmap_size=0')
    has_index = 'runr_retention_index' in {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    has_updated=any(r[1]=='updated_at' for r in db.execute('pragma table_info(jobs)'))
    if apply:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS runr_retired_jobs(job_key TEXT PRIMARY KEY,reason TEXT NOT NULL,retired_at TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS runr_job_retention_progress(id INTEGER PRIMARY KEY,cursor INTEGER NOT NULL)')
            db.execute(f"CREATE TRIGGER IF NOT EXISTS runr_no_retired_job_reinsert BEFORE INSERT ON jobs WHEN EXISTS(SELECT 1 FROM runr_retired_jobs WHERE job_key=NEW.{key}) BEGIN SELECT RAISE(IGNORE); END")
    has_progress = apply or 'runr_job_retention_progress' in tables
    prior = db.execute('SELECT cursor FROM runr_job_retention_progress WHERE id=1').fetchone() if has_progress else None
    cursor = int(prior[0]) if prior else 0
    related = []
    if source == 'linkedin':
        for table in ('search_cards','detail_queue','detail_attempts','job_company_observations'):
            if table in tables and key in {r[1] for r in db.execute('PRAGMA table_info('+table+')')}:
                related.append(table)
    deadline = time.monotonic()+max_seconds
    if source=='linkedin':
        result['terminal_diagnostics']=terminal_diagnostics(db,(current-timedelta(days=30)).date().isoformat(),apply=apply)
    if apply and has_index:
        # Old auxiliary records can survive a previous primary-only purge.
        # Use tombstones only when the source row is still absent.
        with db:
            for table in related:
                db.execute(f'''DELETE FROM {table} WHERE rowid IN (
                   SELECT t.rowid FROM {table} t JOIN runr_retired_jobs r ON r.job_key=t.{key}
                   WHERE NOT EXISTS(SELECT 1 FROM jobs j WHERE j.{key}=r.job_key) LIMIT ?)''',(batch_size*2,))
            db.execute(f'''DELETE FROM runr_retention_index WHERE rowid IN (
                SELECT i.rowid FROM runr_retention_index i WHERE i.source=?
                AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.{key}=i.job_key) LIMIT ?)''',(source,batch_size*2))
            # Keep the identity until its auxiliary rows have also drained.
            for table in related:
                indexed=any([r[2] for r in db.execute(f'pragma index_info("{idx[1]}")')][:1]==[key]
                            for idx in db.execute(f'pragma index_list("{table}")'))
                if not indexed:
                    db.execute(f'CREATE INDEX IF NOT EXISTS idx_runr_retention_{table} ON {table}({key})')
            clear=''.join(f' AND NOT EXISTS(SELECT 1 FROM {table} t WHERE t.{key}=r.job_key)' for table in related)
            db.execute(f'''DELETE FROM runr_retired_jobs WHERE rowid IN (
                SELECT r.rowid FROM runr_retired_jobs r WHERE retired_at<? {clear} LIMIT ?)''',
                ((current-timedelta(days=30)).isoformat(),batch_size*2))
    try:
        while time.monotonic() < deadline:
            cutoff = (current - timedelta(days=30)).date().isoformat()
            if has_index and has_updated:
                # Reused rowids and missing index rows cannot mask expired jobs.
                # A fresh update always overrides an old retention index date.
                rows=db.execute(f'''SELECT rowid,{key},NULL FROM jobs
                    WHERE rowid>? AND date(updated_at)<date(?) ORDER BY rowid LIMIT ?''',
                    (cursor,cutoff,batch_size)).fetchall()
            elif has_index:
                rows = db.execute("SELECT i.cursor,j."+key+",NULL FROM jobs j JOIN runr_retention_index i ON i.source=? AND i.job_key=j."+key+" WHERE i.cursor>? AND i.retention_date IS NOT NULL AND date(i.retention_date)<date(?) ORDER BY i.cursor LIMIT ?", (source,cursor,cutoff,batch_size)).fetchall()
            else:
                rows = db.execute(f"SELECT rowid,{key},{field} FROM jobs WHERE rowid>? ORDER BY rowid LIMIT ?", (cursor,batch_size)).fetchall()
            if not rows:
                result['pass_complete'] = True
                if apply:
                    with db: db.execute('INSERT OR REPLACE INTO runr_job_retention_progress VALUES(1,0)')
                break
            if has_index:
                selected = [(identity, 'retention_30_days', current.isoformat()) for rowid, identity, raw in rows]
            else:
                selected = []
                for rowid, identity, raw in rows:
                    payload = json.loads(raw)
                    reason = exclusion_reason(payload,now=current)
                    if not reason and profession_override(payload.get('job_title') or payload.get('title'), '') == ('blue',[]):
                        reason = 'blue_collar_rules'
                    if reason: selected.append((identity,reason,current.isoformat()))
            result['scanned'] += len(rows)
            result['candidates'] += len(selected)
            cursor = rows[-1][0]
            if apply:
                db.execute('BEGIN IMMEDIATE')
                with db:
                    db.executemany('INSERT OR IGNORE INTO runr_retired_jobs VALUES(?,?,?)',selected)
                    ids = json.dumps([r[0] for r in selected])
                    for table in related:
                        db.execute(f'DELETE FROM {table} WHERE {key} IN (SELECT value FROM json_each(?))',(ids,))
                    if has_index:
                        db.execute('DELETE FROM runr_retention_index WHERE source=? AND job_key IN (SELECT value FROM json_each(?))',(source,ids))
                    db.execute(f'DELETE FROM jobs WHERE {key} IN (SELECT value FROM json_each(?))',(ids,))
                    db.execute('INSERT OR REPLACE INTO runr_job_retention_progress VALUES(1,?)',(cursor,))
                result['removed'] += len(selected)
        result['remaining_jobs'] = db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
        result['reusable_bytes'] = db.execute('PRAGMA freelist_count').fetchone()[0] * db.execute('PRAGMA page_size').fetchone()[0]
        return result
    finally:
        db.close()


def main():
    import fcntl
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-root',type=Path,default=Path('/srv/runr/state/active'))
    parser.add_argument('--lock-root',type=Path,default=Path('/srv/runr/state/locks'))
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--batch-size',type=int,default=500)
    parser.add_argument('--max-seconds',type=int,default=30)
    parser.add_argument('--receipt',type=Path)
    args = parser.parse_args()
    streams = []
    for name in ('publisher','linkedin','employer'):
        stream = (args.lock_root / (name+'.lock')).open('a')
        try: fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return 75
        streams.append(stream)

    result = [maintain(args.state_root/source/('master_'+source+'_jobs_state.db'),source,
                      apply=args.apply,batch_size=args.batch_size,max_seconds=args.max_seconds) for source in ('linkedin','employer')]
    rendered = json.dumps(result)
    if args.receipt:
        temporary = args.receipt.with_suffix('.tmp')
        temporary.write_text(rendered+'\n')
        temporary.replace(args.receipt)
    print(rendered)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())




