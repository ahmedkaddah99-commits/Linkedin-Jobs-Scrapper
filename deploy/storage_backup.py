"""Consistent local SQLite backups with explicit off-host acknowledgement.

No provider credentials. Acknowledgements come only after the receiver restores
and checks the complete database. Never delete an unacknowledged old generation.
"""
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
    # Snapshot and gzip coexist until verification; compression is not a promise.
    if shutil.disk_usage(root).free < 2*database.stat().st_size+8*1024**3:
        raise RuntimeError('insufficient snapshot headroom; serving reserve is eight GiB')
    stamp=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
    folder=root/stamp;folder.mkdir(mode=0o700)
    snapshot=folder/'snapshot.sqlite3';archive=folder/'database.sqlite3.gz'
    with sqlite3.connect('file:'+database.as_posix()+'?mode=ro',uri=True,timeout=30) as source:
        source.execute('BEGIN');source.execute('SELECT name FROM sqlite_schema LIMIT 1').fetchone()
        with sqlite3.connect(snapshot) as target:
            source.backup(target,pages=2048,sleep=0.05)
        source.rollback()
    digest=hashlib.sha256();size=0
    with snapshot.open('rb') as source, archive.open('wb') as raw:
        with gzip.GzipFile(fileobj=raw,mode='wb',compresslevel=1,mtime=0) as zipped:
            for chunk in iter(lambda:source.read(8*1024**2),b''):
                digest.update(chunk);size+=len(chunk);zipped.write(chunk)
        raw.flush();os.fsync(raw.fileno())
    with archive.open('rb') as source:compressed=hashlib.file_digest(source,'sha256').hexdigest()
    receipt={'generation':stamp,'created_at':time.time(),'database_bytes':size,
             'database_sha256':digest.hexdigest(),'compressed_sha256':compressed,
             'compressed_bytes':archive.stat().st_size,'sqlite_snapshot_consistent':True}
    atomic(folder/'receipt.json',receipt);atomic(latest,receipt)
    snapshot.unlink()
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
            receipt.update(verified_at=time.time(),full_offhost_readback_verified=True)
            atomic(folder/'offhost-verified.json',receipt)
            if role=='app':atomic(args.root.parent/'recovery-verified.json',receipt)
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':main()
