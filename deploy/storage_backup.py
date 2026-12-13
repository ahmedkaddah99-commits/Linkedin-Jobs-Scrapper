"""Consistent local SQLite backups with explicit off-host acknowledgement.

No provider credentials. Acknowledgements come only after the receiver restores
and checks the complete database. Never delete an unacknowledged old generation.
"""
from contextlib import closing
import argparse
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time


def atomic(path, value):
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2));temporary.replace(path)


def create(root, database):
    latest=root/'latest.json'
    if latest.exists():
        existing=json.loads(latest.read_text())
        if time.time()-existing['created_at']<20*3600:
            return existing
    generations=sorted(p for p in root.glob('20*') if p.is_dir())
    if len(generations)>=2 and any(not (p/'offhost-verified.json').exists() for p in generations[:-1]):
        raise RuntimeError('off-host receiver must acknowledge old backups before another generation')
    reserve = 8 * 1024**3
    if shutil.disk_usage(root).free < reserve + 256 * 1024**2:
        raise RuntimeError("insufficient backup headroom")
    stamp=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
    folder=root/stamp
    # A single unpublished generation. Rebuild after interruption under backup.lock.
    pending=root/'.pending'
    pending.mkdir(exist_ok=True,mode=0o700)
    snapshot=pending/'snapshot.sqlite3'
    archive=pending/'database.sqlite3.gz'
    snapshot.unlink(missing_ok=True)
    archive.unlink(missing_ok=True)
    digest=hashlib.sha256()
    size=0
    try:
        with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as source:
            source.execute('BEGIN')
            source.execute('SELECT name FROM sqlite_schema LIMIT 1').fetchone()
            # With an empty WAL the pinned reader sees only the main file.
            # Later commits may append frames, but cannot checkpoint past it.
            wal=Path(str(database)+'-wal')
            direct=(source.execute('PRAGMA journal_mode').fetchone()==('wal',)
                    and (not wal.exists() or wal.stat().st_size==0))
            if not direct:
                if shutil.disk_usage(root).free < reserve + database.stat().st_size*2:
                    raise RuntimeError('active journal requires online snapshot headroom')
                with closing(sqlite3.connect(snapshot)) as target:
                    source.backup(target,pages=2048,sleep=0.05)
                source.rollback()
            before=database.stat()
            with (database if direct else snapshot).open('rb') as stream, archive.open('xb') as raw:
                with gzip.GzipFile(fileobj=raw,mode='wb',compresslevel=1,mtime=0) as zipped:
                    for chunk in iter(lambda:stream.read(8*1024**2),b''):
                        if shutil.disk_usage(root).free < reserve+32*1024**2:
                            raise RuntimeError('backup reserve reached')
                        digest.update(chunk)
                        size+=len(chunk)
                        zipped.write(chunk)
                raw.flush()
                os.fsync(raw.fileno())
            after=database.stat()
            if direct and (size!=before.st_size or before.st_ino!=after.st_ino
                           or before.st_mtime_ns!=after.st_mtime_ns or size!=after.st_size):
                raise RuntimeError('main database changed during snapshot')
            source.rollback()
    except BaseException:
        archive.unlink(missing_ok=True)
        raise
    finally:
        snapshot.unlink(missing_ok=True)
    with archive.open('rb') as source:compressed=hashlib.file_digest(source,'sha256').hexdigest()
    receipt={'generation':stamp,'created_at':time.time(),'database_bytes':size,
             'database_sha256':digest.hexdigest(),'compressed_sha256':compressed,
             'compressed_bytes':archive.stat().st_size,'sqlite_snapshot_consistent':True}
    atomic(pending/'receipt.json',receipt)
    pending.rename(folder)
    atomic(latest,receipt)
    for old in sorted(p for p in root.glob('20*') if p.is_dir())[:-2]:
        if not (old/'offhost-verified.json').exists():
            raise RuntimeError('refusing to remove an unacknowledged generation')
        shutil.rmtree(old)
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['create','describe','ack'])
    parser.add_argument('--root',type=Path,default=Path('/var/lib/runr/storage-policy/backups'))
    parser.add_argument('--db',type=Path,default=Path('/var/lib/runr/customer-candidate-db/backend.sqlite3'))
    parser.add_argument('--role',choices=['app','linkedin','employer','registry'],default='app')
    parser.add_argument('--all',action='store_true')
    args=parser.parse_args();args.root.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (args.root/'backup.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        databases={'app':str(args.db)}
        configuration=Path('/etc/runr/storage-backup-databases.json')
        if configuration.exists():databases=json.loads(configuration.read_text())
        if args.mode in ('create','describe'):
            receipts=[]
            for role in databases if args.all else [args.role]:
                if role not in {'app','linkedin','employer','registry'}:raise ValueError('invalid backup role')
                root=args.root/role;root.mkdir(exist_ok=True,mode=0o700)
                item=create(root,Path(databases[role])) if args.mode=='create' else json.loads((root/'latest.json').read_text())
                item['role']=role;receipts.append(item)
            receipt={'backups':receipts} if args.all else receipts[0]
        else:
            received=json.load(sys.stdin)
            role=received.get('role','app')
            if role not in {'app','linkedin','employer','registry'}:raise ValueError('invalid backup role')
            name=received['generation']
            if not name or any(c not in '0123456789TZ' for c in name):raise ValueError('invalid generation')
            folder=args.root/role/name
            receipt=json.loads((folder/'receipt.json').read_text())
            for key in ('database_sha256','compressed_sha256','database_bytes','compressed_bytes'):
                if received[key]!=receipt[key]:raise ValueError('off-host checksum mismatch')
            if received.get('integrity_check')!='ok' or received.get('foreign_key_violations')!=0:
                raise ValueError('off-host restore checks must pass')
            if (folder/'offhost-verified.json').exists():
                receipt=json.loads((folder/'offhost-verified.json').read_text())
            else:
                receipt.update(verified_at=time.time(),full_offhost_readback_verified=True)
            # The oldest surviving snapshot, not the last successful ACK,
            # bounds evidence retirement when a receiver misses a day.
            oldest=received.get('oldest_retained_generation')
            if oldest:
                time.strptime(oldest,'%Y%m%dT%H%M%SZ')
                if oldest>name:raise ValueError('invalid receiver generation floor')
                receipt['oldest_retained_generation']=min(oldest,*(p.name for p in (args.root/role).glob('20*') if p.is_dir()))
            else:
                receipt.pop('oldest_retained_generation',None)
            atomic(folder/'offhost-verified.json',receipt)
            if role=='app' and json.loads((args.root/role/'latest.json').read_text())['generation']==name:atomic(args.root.parent/'recovery-verified.json',receipt)
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':main()
