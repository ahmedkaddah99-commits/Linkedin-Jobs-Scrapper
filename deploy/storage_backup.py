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
import re
from pathlib import Path
import shutil
import sqlite3
import sys
import time


def atomic(path, value):
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2));temporary.replace(path)


def next_daily_slot(created_at, now):
    # Match the persistent 03:30 UTC timer. A late catch-up must not
    # consume the following day. Never create two copies in one slot.
    start = 3 * 3600 + 30 * 60
    return (now-start)//86400 > (created_at-start)//86400


def create(root, database):
    latest=root/'latest.json'
    generations=sorted(p for p in root.glob('20*') if p.is_dir())
    if generations:
        newest=generations[-1]
        existing=json.loads((newest/'receipt.json').read_text())
        if existing['generation']!=newest.name:
            raise RuntimeError('invalid published generation')
        if not latest.exists() or json.loads(latest.read_text())!=existing:
            # Recover a crash between directory publication and pointer update.
            if latest.exists() and json.loads(latest.read_text())['generation']>=newest.name:
                raise RuntimeError('backup pointer inconsistent')
            with (newest/'database.sqlite3.gz').open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=existing['compressed_sha256']:
                    raise RuntimeError('damaged unpublished snapshot')
            atomic(latest,existing)
        if any(not (p/'offhost-verified.json').exists() for p in generations[:-1]):
            raise RuntimeError('old unacknowledged backup')
        for old in generations[:-2]:
            shutil.rmtree(old)
        # The receiver can only request latest. Never advance past a missed ACK.
        if not (newest/'offhost-verified.json').exists() or not next_daily_slot(existing['created_at'], time.time()):
            return existing
    elif latest.exists():
        raise RuntimeError('missing backup generation')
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
            failures=[]
            for role in databases if args.all else [args.role]:
                if role not in {'app','linkedin','employer','registry'}:raise ValueError('invalid backup role')
                root=args.root/role;root.mkdir(exist_ok=True,mode=0o700)
                try:
                    item=create(root,Path(databases[role])) if args.mode=='create' else json.loads((root/'latest.json').read_text())
                except Exception as exc:
                    if not args.all:
                        raise
                    failures.append((role,type(exc).__name__))
                    continue
                item['role']=role;receipts.append(item)
            if failures and args.mode=='create':
                raise RuntimeError(f'backup creation failed: {failures}')
            receipt={'backups':receipts,'failures':failures} if args.all else receipts[0]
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
            if role=='app':
                proof=received['evidence']
                if (proof.get('full_offhost_readback_verified') is not True
                        or not 0<=proof['objects']<=1500000 or not 36<=proof['bytes']<=16<<30
                        or proof['legacy_missing']!=0 or any(
                            not re.fullmatch('[0-9a-f]{64}',proof[key]) for key in ('inventory_sha256','pack_sha256'))):
                    raise ValueError('invalid evidence receipt')
                prior = receipt.get('evidence')
                if name == '20261213T122756Z':
                    supplement = dict(supplemental_objects=3142,
                        supplemental_inventory_sha256='33b4c49a8590cc21219c03bfd25c004585f7a5131cba5bf92090d0ec91a8bc70')
                    if not prior or any(proof.get(k)!=v for k,v in supplement.items()):
                        raise ValueError('verified supplemental inventory required')
                    prior = dict(prior,legacy_missing=0,**supplement)
                if prior is not None and prior!=proof:
                    raise ValueError('off-host evidence changed')
                receipt['evidence']=proof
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
            if role=='app' and json.loads((args.root/role/'latest.json').read_text())['generation']==name:
                atomic(args.root.parent/'evidence-recovery-verified.json',
                       dict(proof,generation=name,verified_at=receipt['verified_at']))
                atomic(args.root.parent/'recovery-verified.json',receipt)
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':main()
