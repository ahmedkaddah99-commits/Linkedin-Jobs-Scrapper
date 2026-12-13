"""Pack only evidence reachable from one verified app backup, then read it back."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__:
    from scripts.astra_evidence_backup import HEADER, MAX, verify
    from backend.acquisition.catalog_storage_policy import referenced_evidence
else:
    from astra_evidence_backup import HEADER, MAX, verify
    from catalog_storage_policy import referenced_evidence

LEGACY = "25d45eb76f63da231c10b55e95826afc41a5ca8696ea3c8a935cac1015914989"
CAP = 16 << 30


def send():
    import boto3
    from botocore.exceptions import ClientError
    from botocore.config import Config
    from concurrent.futures import ThreadPoolExecutor
    from backend.acquisition.catalog_storage_policy import effective_service_environment

    env = effective_service_environment("runr-api-candidate.service")
    client = boto3.client("s3", endpoint_url=env["S3_ENDPOINT_URL"],
        aws_access_key_id=env["S3_ACCESS_KEY_ID"], aws_secret_access_key=env["S3_SECRET_ACCESS_KEY"],
        region_name=env.get("S3_REGION", "auto"), config=Config(signature_version="s3v4",
        s3={"addressing_style": "path"}, connect_timeout=5, read_timeout=20, retries={"max_attempts": 2}))

    def get(key):
        try:
            obj = client.get_object(Bucket=env["S3_BUCKET"], Key="private/catalog/evidence/"+key.hex()+".json.gz")
        except ClientError as error:
            if error.response["Error"]["Code"] == "NoSuchKey":
                return HEADER.pack(key, 0)
            raise
        blob = obj["Body"].read(MAX+1)
        if not 0 < len(blob) <= MAX or verify(blob) != key:
            raise ValueError("bad source evidence")
        return HEADER.pack(key, len(blob)) + blob

    raw = sys.stdin.buffer.read(32*50000+1)
    if len(raw) % 32:
        raise ValueError("invalid request")
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in range(0, len(raw), 96):
            for frame in pool.map(get, [raw[n:n+32] for n in range(i, min(len(raw), i+96), 32)]):
                sys.stdout.buffer.write(frame)


def frames(stream, count, *, remote=False):
    for _ in range(count):
        header = stream.read(HEADER.size)
        if len(header) != HEADER.size:
            raise ValueError("truncated evidence header")
        key, size = HEADER.unpack(header)
        if remote and size == 0:
            yield key, None
            continue
        if not 0 < size <= MAX:
            raise ValueError("bad evidence size")
        blob = stream.read(size)
        if len(blob) != size:
            raise ValueError("short evidence")
        yield key, blob
    if stream.read(1):
        raise ValueError("extra evidence")


def fetch(host, keys):
    if len(keys) > 50000:
        raise RuntimeError("daily evidence delta exceeds fetch budget")
    # Use the service's current release and its existing object-store binding.
    import inspect
    script = ("import sys,subprocess,hashlib,zlib,struct\n"
              "assert sys.version_info[:3]==(3,12,7)\n"
              "sys.path.insert(0,subprocess.check_output(['systemctl','show','runr-api-candidate','-p','WorkingDirectory','--value'],text=True).strip())\n"
              "HEADER=struct.Struct(\">32sI\");MAX=64<<20\n"
              + inspect.getsource(verify) + inspect.getsource(send) + "\nsend()").encode()
    cmd = "sudo -n nice -n 15 /opt/runr/.venv/bin/python -c 'import sys;exec(sys.stdin.buffer.read("+str(len(script))+"))'"
    with subprocess.Popen(["ssh","-o","BatchMode=yes","-o","ServerAliveInterval=20",host,cmd],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(script + b"".join(keys))
            proc.stdin.close()
            yield from frames(proc.stdout, len(keys), remote=True)
            if proc.wait():
                raise RuntimeError("remote evidence transfer failed")
        finally:
            if proc.poll() is None:
                proc.kill()


def required(db):
    keys = set()
    for ref in referenced_evidence(db):
        match = re.fullmatch(r"private/catalog/evidence/([0-9a-f]{64})\.json\.gz", ref)
        if not match:
            raise ValueError("unknown evidence reference")
        keys.add(bytes.fromhex(match[1]))
    return keys


def inventory(keys):
    return hashlib.sha256(b"".join(sorted(keys))).digest()


def build(folder, keys, host):
    root = folder.parents[2] / "astra"
    legacy = root / "legacy-gaps.txt"
    missing = set()
    if legacy.exists():
        gaps = legacy.read_text().splitlines()
        if hashlib.sha256("".join(gaps).encode()).hexdigest() != LEGACY:
            raise ValueError("historical gap list changed")
        missing = keys.intersection(bytes.fromhex(gap) for gap in gaps)
    historical = missing
    missing = set()
    needed = keys.copy()
    if len(needed) > 1500000 or shutil.disk_usage(folder).free < 9 << 30:
        raise RuntimeError("evidence count cap")
    pending = folder / "evidence.pending"
    digest = inventory(needed)
    remaining = needed.copy()
    previous = sorted(folder.parent.glob("20*/evidence.pack"), reverse=True)
    # The bootstrap snapshot includes both a full pre-compaction inventory
    # and a post-compaction readback. Both rotate with that generation.
    caches = previous[:1]
    if caches and (caches[0].parent / "current" / "evidence.pack").exists():
        caches.insert(0, caches[0].parent / "current" / "evidence.pack")
    with pending.open("wb") as out:
        out.write(HEADER.pack(digest, len(needed)))

        def append(key, blob):
            if key not in remaining or verify(blob) != key:
                raise ValueError("unexpected evidence")
            if out.tell()+HEADER.size+len(blob) > CAP or (
                (len(remaining) % 256 == 0 or len(blob) > 1 << 20) and shutil.disk_usage(folder).free < 9 << 30
            ):
                raise RuntimeError("evidence disk reserve")
            out.write(HEADER.pack(key, len(blob)) + blob)
            remaining.remove(key)

        for cache in caches or [root / "evidence.pack"]:
            if not remaining or not cache.exists():
                continue
            with cache.open("rb", buffering=4<<20) as stream:
                _, count = HEADER.unpack(stream.read(HEADER.size))
                for key, blob in frames(stream, count):
                    if key in remaining:
                        append(key, blob)
        delta = len(remaining)
        if remaining:
            for key, blob in fetch(host, remaining.copy()):
                if blob is None:
                    if key not in historical or key not in remaining:
                        raise ValueError("unverified evidence gap")
                    missing.add(key)
                    remaining.remove(key)
                    needed.remove(key)
                else:
                    append(key, blob)
        digest = inventory(needed)
        out.seek(0)
        out.write(HEADER.pack(digest, len(needed)))
    with pending.open("rb") as stream:
        if HEADER.unpack(stream.read(HEADER.size)) != (digest, len(needed)):
            raise ValueError("incorrect inventory")
        for key, blob in frames(stream, len(needed)):
            if verify(blob) != key:
                raise ValueError("invalid evidence readback")
            needed.remove(key)
    if needed or remaining:
        raise ValueError("incomplete evidence pack")
    with pending.open("rb") as stream:
        pack_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    receipt = dict(pack_sha256=pack_sha256, objects=len(keys)-len(missing), bytes=pending.stat().st_size,
                   inventory_sha256=digest.hex(), fetched=delta-len(missing), checked_remote=delta, legacy_missing=len(missing),
                   full_offhost_readback_verified=True)
    pending.replace(folder / "evidence.pack")
    (folder / "evidence.json").write_text(json.dumps(receipt))
    return receipt
