"""Read-only, bounded off-host copy of Runr's local Garage content-addressed envelopes.

The block scan is only a speed optimization. Every output object must match an
inventory key and plaintext digest. Fetch split or inline objects through S3.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import time

MAX = 64 << 20
HEADER = struct.Struct('>32sI')


def verify(blob):
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as gz:
        body = gz.read(MAX+1)
    if len(body)>MAX:
        raise ValueError('oversized envelope')
    return hashlib.sha256(body).digest()


def send():
    import ctypes
    import ctypes.util
    import os
    root=Path('/var/lib/runr-temporary-storage')
    source=sqlite3.connect((root/'meta/db.sqlite').as_uri()+'?mode=ro',uri=True)
    pattern=re.compile(rb'private/catalog/evidence/([0-9a-f]{64})\.json\.gz$')
    keys={bytes.fromhex(m[1].decode()) for k, in source.execute('SELECT k FROM tree_object_COLON_table')
          if (m:=pattern.search(k))}
    source.close()
    if not 0<len(keys)<1500000:
        raise RuntimeError('invalid evidence inventory')
    print('metadata inventory',len(keys),file=sys.stderr,flush=True)
    out=sys.stdout.buffer
    out.write(HEADER.pack(hashlib.sha256(b''.join(sorted(keys))).digest(),len(keys)))
    z=ctypes.CDLL(ctypes.util.find_library('zstd'))
    z.ZSTD_decompress.restype=ctypes.c_size_t
    z.ZSTD_decompress.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_void_p,ctypes.c_size_t]
    dst=ctypes.create_string_buffer(2<<20)
    def emit(key,blob):
        if key in keys:
            out.write(HEADER.pack(key,len(blob)))
            out.write(blob)
            keys.remove(key)
    for folder,dirs,files in os.walk(root/'data'):
        dirs.sort()
        for name in sorted(files):
            if not re.fullmatch('[a-f0-9]{64}(.zst)?',name):continue
            path=Path(folder,name)
            if path.is_symlink() or path.stat().st_size>len(dst):continue
            blob=path.read_bytes()
            if name.endswith('.zst'):
                n=z.ZSTD_decompress(dst,len(dst),blob,len(blob))
                if n>len(dst):continue
                blob=dst[:n]
            try:
                key=verify(blob)
            except (OSError,ValueError,EOFError):
                continue
            emit(key,blob)
    if len(keys)>5000:raise RuntimeError('unsupported block layout')
    if keys:
        import boto3
        from botocore.config import Config
        from backend.acquisition.catalog_storage_policy import effective_service_environment
        env=effective_service_environment('runr-api-candidate.service')
        client=boto3.client('s3',endpoint_url=env['S3_ENDPOINT_URL'],aws_access_key_id=env['S3_ACCESS_KEY_ID'],
                            aws_secret_access_key=env['S3_SECRET_ACCESS_KEY'],region_name=env.get('S3_REGION','auto'),
                            config=Config(signature_version='s3v4',s3={'addressing_style':'path'},retries={'max_attempts':2}))
        for key in list(keys):
            obj=client.get_object(Bucket=env['S3_BUCKET'],Key='private/catalog/evidence/'+key.hex()+'.json.gz')
            blob=obj['Body'].read(MAX+1)
            if len(blob)>MAX or verify(blob)!=key:raise ValueError('invalid object')
            emit(key,blob)
    out.flush()


def receive(folder,release):
    folder.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(folder).free<24<<30:raise RuntimeError('receiver reserve')
    path=folder/'evidence.pending'
    if not re.fullmatch('[0-9a-f]{12}',release):raise ValueError('bad release')
    with subprocess.Popen(['ssh','runr-vps','cd /srv/runr/releases/astra-acq-'+release+
        ' && sudo -n nice -n 15 /opt/runr/.venv/bin/python - --send'],stdin=subprocess.PIPE,stdout=subprocess.PIPE) as process:
        process.stdin.write(Path(__file__).read_bytes())
        process.stdin.close()
        expected,count=HEADER.unpack(process.stdout.read(HEADER.size))
        with path.open('wb') as out:
            out.write(HEADER.pack(expected,count))
            for i in range(count):
                key,size=HEADER.unpack(process.stdout.read(HEADER.size))
                if not 0<size<=MAX or out.tell()+size>16<<30:raise RuntimeError('evidence byte cap')
                blob=process.stdout.read(size)
                if len(blob)!=size or verify(blob)!=key:raise ValueError('transport mismatch')
                out.write(HEADER.pack(key,size))
                out.write(blob)
                if (i+1)%50000==0:print('received',i+1,flush=True)
        if process.wait()!=0:raise RuntimeError('sender failed')
    seen=set()
    with path.open('rb') as inp:
        if HEADER.unpack(inp.read(HEADER.size))!=(expected,count):raise ValueError('header mismatch')
        for _ in range(count):
            key,size=HEADER.unpack(inp.read(HEADER.size))
            if verify(inp.read(size))!=key:raise ValueError('readback mismatch')
            seen.add(key)
        if inp.read(1) or len(seen)!=count or hashlib.sha256(b''.join(sorted(seen))).digest()!=expected:
            raise ValueError('inventory mismatch')
    receipt=dict(objects=count,bytes=path.stat().st_size,inventory_sha256=expected.hex(),
                 verified_at=time.time(),full_offhost_readback_verified=True)
    path.replace(folder/'evidence.pack')
    (folder/'evidence.json').write_text(json.dumps(receipt))
    print(json.dumps(receipt))


if __name__=='__main__':
    if sys.version_info[:3]!=(3,12,7):raise RuntimeError('unexpected runtime')
    parser=argparse.ArgumentParser()
    parser.add_argument('--send',action='store_true')
    parser.add_argument('--folder',type=Path)
    parser.add_argument('--release')
    args=parser.parse_args()
    if args.send:send()
    else:receive(args.folder,args.release)
