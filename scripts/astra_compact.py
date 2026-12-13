"""One-off SQLite maintenance under ingestion, backup and publisher locks."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.acquisition.catalog_storage_policy import catalog_lock
from scripts.maintain_storage_policy import verify_history


def plan(db,free):
    size=db.execute('pragma page_size').fetchone()[0]
    allocated=size*db.execute('pragma page_count').fetchone()[0]
    reusable=size*db.execute('pragma freelist_count').fetchone()[0]
    required=2*allocated+(10<<30)
    if free<required:raise RuntimeError('insufficient room for copy, WAL and reserve')
    return dict(allocated=allocated,reusable=reusable,required=required,free=free)


def compact(path,state,apply=False):
    import fcntl
    proof=json.loads((state/'recovery-verified.json').read_text())
    if not (proof.get('full_offhost_readback_verified') and proof.get('sqlite_snapshot_consistent')
            and time.time()-86400<=proof['created_at']<=proof['verified_at']<=time.time()):
        raise RuntimeError('fresh recovery proof required')
    if not os.environ.get('RUNR_CATALOG_MAINTENANCE_LOCK'):raise RuntimeError('lock required')
    with contextlib.ExitStack() as stack:
        for p in (state/'backups/backup.lock',Path('/srv/runr/state/employer-focus-publication.lock'),
                  Path('/srv/runr/state/job-availability.lock'),Path('/srv/runr/state/description-worker.lock')):
            stream=stack.enter_context(p.open('rb'))
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        stack.enter_context(catalog_lock(exclusive=True))
        verify_history(path)
        db=stack.enter_context(contextlib.closing(sqlite3.connect(path.resolve(strict=True).as_uri()+'?mode=rw',uri=True,timeout=15)))
        if db.execute('pragma journal_mode').fetchone()[0]!='wal':raise RuntimeError('WAL required')
        receipt=plan(db,shutil.disk_usage(path).free)
        receipt.update(apply=apply,started=time.time())
        print(json.dumps(receipt),flush=True)
        if not apply:return
        if receipt['reusable']<receipt['allocated']//3:raise RuntimeError('insufficient fragmentation')
        db.execute('pragma synchronous=FULL')
        db.execute('pragma cache_size=-65536')
        if db.execute('pragma wal_checkpoint(truncate)').fetchone()[0]:raise RuntimeError('busy WAL')
        db.execute('VACUUM')
        receipt['checkpoint']=db.execute('pragma wal_checkpoint(truncate)').fetchone()
        verify_history(path)
        if db.execute('pragma quick_check').fetchall()!=[('ok',)] or db.execute('pragma foreign_key_check').fetchone():
            raise RuntimeError('failed post-compaction check')
        receipt.update(after=path.stat().st_size,free_after=shutil.disk_usage(path).free,finished=time.time())
        tmp=state/'compact.tmp'
        tmp.write_text(json.dumps(receipt))
        tmp.replace(state/'compact.json')
        print(json.dumps(receipt),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    if sys.version_info[:3]!=(3,12,7):raise RuntimeError('project Python required')
    compact(Path('/var/lib/runr/customer-candidate-db/backend.sqlite3'),Path('/var/lib/runr/storage-policy'),args.apply)
