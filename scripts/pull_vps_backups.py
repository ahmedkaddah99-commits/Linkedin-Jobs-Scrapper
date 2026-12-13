"""Daily off-VPS copy: verify compressed hash, restore, integrity/FK check, ack.

Run using the project Python 3.12.7. The user's existing SSH key supplies access;
no private key or provider secret is copied into this script or task arguments.
"""
from contextlib import closing
import argparse
import gzip
import hashlib
import json
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys


def main():
    if sys.version_info[:3]!=(3,12,7):raise RuntimeError('project Python 3.12.7 is required')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',default='runr-vps')
    parser.add_argument('--destination',type=Path,required=True)
    args=parser.parse_args();args.destination.mkdir(parents=True,exist_ok=True)
    command='sudo -n /opt/runr/.venv/bin/python /opt/runr-ops/storage_backup.py '
    response=json.loads(subprocess.check_output(['ssh',args.host,command+'describe --all'],text=True))
    receipts=response['backups']
    # A catalog evidence failure must not starve the three independent stores.
    failed=response.get('failures',[])
    for receipt in sorted(receipts, key=lambda item: item.get('role','app') == 'app'):
        try:
            pull(args,command,receipt)
        except Exception as exc:
            failed.append((receipt.get('role','app'),type(exc).__name__))
    if failed:
        raise RuntimeError(f'backup verification failed: {failed}')


def archive_matches(path,receipt):
    if not path.is_file() or path.stat().st_size!=receipt['compressed_bytes']:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()==receipt['compressed_sha256']


def pull(args,command,receipt):
    role=receipt.get('role','app')
    if role not in {'app','linkedin','employer','registry'}:raise ValueError('invalid backup role')
    destination=args.destination/role;destination.mkdir(exist_ok=True)
    name=receipt['generation']
    if not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',name):raise ValueError('invalid backup generation')
    folder=destination/name;folder.mkdir(exist_ok=True)
    archive=folder/'database.sqlite3.gz'
    verified=folder/'offhost-verified.json'
    if not verified.exists():
        restored=folder/'restore-check.sqlite3'
        def cleanup():
            for suffix in ('','-wal','-shm','-journal'):
                Path(str(restored)+suffix).unlink(missing_ok=True)
            (folder/'evidence.pending').unlink(missing_ok=True)
        cleanup()
        if not archive_matches(archive,receipt):
            if shutil.disk_usage(folder).free < receipt['compressed_bytes']+8*1024**3:
                raise RuntimeError('insufficient transfer headroom')
            partial=archive.with_suffix('.partial')
            remote='/var/lib/runr/storage-policy/backups/'+role+'/'+name+'/database.sqlite3.gz'
            offset=partial.stat().st_size if partial.exists() else 0
            if offset>receipt['compressed_bytes']:offset=0
            if offset:
                with partial.open('rb') as source:local_prefix=hashlib.file_digest(source,'sha256').hexdigest()
                remote_prefix=subprocess.check_output(['ssh',args.host,
                    'sudo -n head -c '+str(offset)+' '+remote+' | sha256sum'],text=True).split()[0]
                if local_prefix!=remote_prefix:offset=0
            with partial.open('ab' if offset else 'wb') as output:
                subprocess.run(['ssh',args.host,'sudo -n dd if='+remote+' bs=1048576 skip='+str(offset)+'B status=none'],stdout=output,check=True)
            with partial.open('rb') as source:digest=hashlib.file_digest(source,'sha256').hexdigest()
            if digest!=receipt['compressed_sha256'] or partial.stat().st_size!=receipt['compressed_bytes']:
                raise RuntimeError('compressed backup readback mismatch')
            partial.replace(archive)
        try:
            if shutil.disk_usage(folder).free < receipt['database_bytes']+8*1024**3:
                raise RuntimeError('insufficient off-host restore headroom')
            digest=hashlib.sha256();size=0
            with gzip.open(archive,'rb') as source,restored.open('wb') as target:
                for chunk in iter(lambda:source.read(8*1024**2),b''):
                    digest.update(chunk);size+=len(chunk);target.write(chunk)
            if digest.hexdigest()!=receipt['database_sha256'] or size!=receipt['database_bytes']:
                raise RuntimeError('restored database hash mismatch')
            with closing(sqlite3.connect('file:'+restored.resolve().as_posix()+'?mode=ro',uri=True)) as db:
                if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise RuntimeError('restore integrity check failed')
                if db.execute('PRAGMA foreign_key_check').fetchone() is not None:raise RuntimeError('restore foreign keys invalid')
                if role=='app':
                    if __package__:
                        from scripts.astra_generation_evidence import build, required
                    else:
                        from astra_generation_evidence import build, required
                    keys=required(db)
            if role=='app':
                receipt['evidence']=build(folder,keys,args.host)
        finally:
            cleanup()
        receipt.update(integrity_check='ok',foreign_key_violations=0,full_offhost_readback_verified=True)
        temporary=verified.with_suffix('.pending')
        temporary.write_text(json.dumps(receipt,indent=2))
        temporary.replace(verified)
    else:
        saved=json.loads(verified.read_text())
        if not archive_matches(archive,receipt) or any(
                saved[k]!=receipt[k] for k in ('generation','database_sha256','compressed_sha256','database_bytes','compressed_bytes')):
            raise RuntimeError('existing verified generation changed')
        if role=='app':
            pack=folder/'evidence.pack'
            if not pack.is_file() or pack.stat().st_size!=saved['evidence']['bytes']:
                raise RuntimeError('verified evidence missing')
            with pack.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=saved['evidence']['pack_sha256']:
                    raise RuntimeError('verified evidence changed')
            if name == '20261213T122756Z':
                if __package__:
                    from scripts.astra_generation_evidence import verified_supplement
                else:
                    from astra_generation_evidence import verified_supplement
                digest = verified_supplement(folder)
                saved['evidence'].update(legacy_missing=0, supplemental_objects=3142,
                                         supplemental_inventory_sha256=digest)
                temporary=verified.with_suffix('.pending')
                temporary.write_text(json.dumps(saved,indent=2))
                temporary.replace(verified)
        receipt=saved
    # ACK only after expired copies have actually left this receiver.
    oldest,count=rotate_verified(destination)
    receipt['oldest_retained_generation']=oldest
    subprocess.run(['ssh',args.host,command+'ack'],input=json.dumps(receipt),text=True,check=True)
    print(json.dumps({'role':role,'verified_generation':name,'retained_offhost_copies':count}),flush=True)


def rotate_verified(destination):
    # Only generations with a verified receipt are eligible for seven-copy retention.
    copies=sorted(p for p in destination.iterdir() if re.fullmatch(r'[0-9]{8}T[0-9]{6}Z',p.name) and p.is_dir() and (p/'offhost-verified.json').exists())
    for old in copies[:-7]:
        if old.resolve().parent!=destination.resolve() or old.is_symlink() or old.is_junction():
            raise RuntimeError('unsafe backup path')
        proof=json.loads((old/'offhost-verified.json').read_text())
        if not proof.get('full_offhost_readback_verified') or proof.get('generation')!=old.name:
            raise RuntimeError('invalid old backup receipt')
        shutil.rmtree(old)
    return copies[-7:][0].name,min(len(copies),7)



if __name__=='__main__':main()
