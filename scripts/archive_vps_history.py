"""Stream an explicit immutable VPS recovery set off-host and verify its archive.

Never removes sources. Generated dependencies can be rebuilt from the preserved
lockfiles. This is an operator tool, separate from recurring retention.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile


def acknowledge(args, receipt):
    if args.kind=='code':receipt['archived_releases']=[Path(p).name for p in receipt['paths'] if Path(p).parent.as_posix()=='/srv/runr/releases']
    ack="from pathlib import Path; p=Path('/var/lib/runr/storage-policy'); p.mkdir(parents=True,exist_ok=True); (p/"+repr(args.kind+'-recovery-verified.json')+").write_text("+repr(json.dumps(receipt,indent=2))+")"
    subprocess.run(['ssh',args.host,'sudo -n /opt/runr/.venv/bin/python -'],input=ack.encode(),check=True)


def main():
    if sys.version_info[:3]!=(3,12,7):raise RuntimeError('project Python 3.12.7 required')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',default='runr-vps')
    parser.add_argument('--paths-json',type=Path,required=True)
    parser.add_argument('--destination',type=Path,required=True)
    parser.add_argument('--kind',choices=['code','historical','evidence'],required=True)
    parser.add_argument('--exclude-dependencies',action='store_true')
    args=parser.parse_args();paths=json.loads(args.paths_json.read_text(encoding='utf-8-sig'))
    if not paths or not all(isinstance(p,str) and p.startswith(('/srv/runr/','/var/lib/runr/','/var/lib/runr-temporary-storage','/home/runradmin/','/var/log/')) for p in paths):
        raise ValueError('explicit Runr recovery paths required')
    args.destination.parent.mkdir(parents=True,exist_ok=True)
    receipt_path=args.destination.with_suffix('.verified.json')
    if receipt_path.exists():
        receipt=json.loads(receipt_path.read_text())
        if receipt['paths']!=paths:raise ValueError('existing receipt covers different paths')
        with args.destination.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest()!=receipt['sha256']:raise RuntimeError('existing archive changed')
        acknowledge(args,receipt)
        print(json.dumps(receipt));return
    code=r'''
import sys,tarfile,hashlib,json,os,time
from pathlib import Path
paths=PATHS
exclude=EXCLUDE
digest=hashlib.sha256();count=0
class Writer:
 def write(self,data):
  global count
  digest.update(data);count+=len(data);return sys.stdout.buffer.write(data)
 def flush(self):sys.stdout.buffer.flush()
def filter_member(member):
 if exclude and any(p in {'.venv','node_modules','__pycache__','.pytest_cache','.git'} for p in Path(member.name).parts):return None
 return member
with tarfile.open(fileobj=Writer(),mode='w|gz',compresslevel=1) as archive:
 for path in paths:
  p=Path(path)
  assert p.is_absolute() and str(p.resolve())==str(p) and p.exists(),path
  archive.add(path,arcname=str(p).lstrip('/'),filter=filter_member)
sys.stdout.buffer.flush()
print('ARCHIVE_RECEIPT '+json.dumps({'sha256':digest.hexdigest(),'bytes':count,'paths':paths,'created_at':time.time()}),file=sys.stderr,flush=True)
'''.replace('PATHS',repr(paths)).replace('EXCLUDE',repr(args.exclude_dependencies))
    partial=args.destination.with_suffix('.partial')
    with partial.open('wb') as output:
        process=subprocess.Popen(['ssh',args.host,'sudo -n /opt/runr/.venv/bin/python -'],stdin=subprocess.PIPE,stdout=output,stderr=subprocess.PIPE)
        process.stdin.write(code.encode());process.stdin.close()
        error=process.stderr.read().decode()
        if process.wait()!=0:raise RuntimeError('archive stream failed: '+error[-500:])
    line=next(line for line in error.splitlines() if line.startswith('ARCHIVE_RECEIPT '))
    receipt=json.loads(line[len('ARCHIVE_RECEIPT '):])
    with partial.open('rb') as source:digest=hashlib.file_digest(source,'sha256').hexdigest()
    if digest!=receipt['sha256'] or partial.stat().st_size!=receipt['bytes']:raise RuntimeError('archive transport checksum mismatch')
    members=0
    with gzip.open(partial,'rb') as stream:
        with tarfile.open(fileobj=stream,mode='r|') as archive:
            for member in archive:
                if member.name.startswith('/') or '..' in Path(member.name).parts:raise RuntimeError('unsafe archive member')
                if member.isfile():
                    with archive.extractfile(member) as source:
                        for _ in iter(lambda:source.read(8*1024**2),b''):pass
                members+=1
        # Drain gzip, including its CRC trailer after the tar end marker.
        for _ in iter(lambda:stream.read(8*1024**2),b''):pass
    partial.replace(args.destination)
    receipt.update(full_offhost_readback_verified=True,verified_at=__import__('time').time(),members=members,
                   archive=str(args.destination.resolve()))
    receipt_path.write_text(json.dumps(receipt,indent=2))
    acknowledge(args,receipt)
    print(json.dumps(receipt),flush=True)


if __name__=='__main__':main()
