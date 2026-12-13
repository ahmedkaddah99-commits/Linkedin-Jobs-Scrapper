"""Recover only the frozen December inventory gaps. Never overwrite an object."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zlib

LIMIT = 64 << 20
INVENTORY = "25d45eb76f63da231c10b55e95826afc41a5ca8696ea3c8a935cac1015914989"


def validate(key, data):
    if len(data) > LIMIT:
        raise ValueError("oversized compressed evidence")
    decoder = zlib.decompressobj(31)
    body = decoder.decompress(data, LIMIT + 1)
    if (len(body) > LIMIT or not decoder.eof or decoder.unused_data
            or hashlib.sha256(body).hexdigest() != key):
        raise ValueError("evidence mismatch")


def recover(key, original, live):
    from botocore.exceptions import ClientError
    name = "private/catalog/evidence/" + key + ".json.gz"

    def read(pair):
        client, bucket = pair
        try:
            response = client.get_object(Bucket=bucket, Key=name)
        except ClientError as error:
            if error.response["Error"]["Code"] == "NoSuchKey":
                return None
            raise
        with response["Body"] as stream:
            data = stream.read(LIMIT + 1)
        validate(key, data)
        return data

    data = read(live)
    if data is not None:
        return data
    data = read(original)
    if data is None:
        return None
    try:
        live[0].put_object(Bucket=live[1], Key=name, Body=data,
                           ContentType="application/gzip", IfNoneMatch="*")
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
    saved = read(live)
    if saved is None:
        raise ValueError("missing after repair")
    return saved


def send(keys):
    from concurrent.futures import ThreadPoolExecutor
    sys.path.insert(0, "/opt/runr-ops")
    import temporary_storage_bridge as bridge

    def binding(original):
        env = bridge.config("runr-api-candidate.service", original=original)
        return bridge.client(env), env["S3_BUCKET"]

    original, live = binding(True), binding(False)
    if original[0].meta.endpoint_url == live[0].meta.endpoint_url:
        raise RuntimeError("expected separate stores")
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in range(0, len(keys), 12):
            for data in pool.map(lambda k: recover(k, original, live), keys[i:i+12]):
                blob = data or b""
                sys.stdout.buffer.write(len(blob).to_bytes(4, "big") + blob)
            sys.stdout.buffer.flush()


def main():
    if sys.version_info[:3] != (3, 12, 7):
        raise RuntimeError("project runtime required")
    if "--send" in sys.argv:
        keys = json.loads(sys.stdin.buffer.read(300000))
    else:
        folder = Path.home()/"Runr Backups"
        keys = (folder/"astra/legacy-gaps.txt").read_text().splitlines()
    if hashlib.sha256("".join(keys).encode()).hexdigest() != INVENTORY or len(keys) != 3102:
        raise ValueError("invalid inventory")
    if "--send" in sys.argv:
        send(keys)
        return
    target = folder/"databases/app/20261213T122756Z/recovered"
    if not target.is_dir():
        raise ValueError("missing recovery generation")
    body = Path(__file__).read_bytes()
    command = ("sudo -n nice -n 15 /opt/runr/.venv/bin/python -c 'import sys;"
               "exec(sys.stdin.buffer.read("+str(len(body))+"))' --send")
    missing = total = 0
    with subprocess.Popen(["ssh","-o","ServerAliveInterval=20","runr-vps",command],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as process:
        process.stdin.write(body + json.dumps(keys).encode())
        process.stdin.close()
        for i, key in enumerate(keys, 1):
            header = process.stdout.read(4)
            size = int.from_bytes(header,"big")
            if len(header) != 4 or size > LIMIT or total+size > 512 << 20:
                raise ValueError("invalid transfer")
            if not size:
                missing += 1
                continue
            data = process.stdout.read(size)
            validate(key, data)
            path = target/key
            if not path.exists():
                pending = path.with_suffix(".pending")
                pending.write_bytes(data)
                validate(key, pending.read_bytes())
                pending.replace(path)
            validate(key, path.read_bytes())
            total += size
            if i % 500 == 0:
                print(i, missing, total, flush=True)
        if process.stdout.read(1) or process.wait():
            raise RuntimeError("incomplete transfer")
    print(json.dumps(dict(verified=len(keys)-missing,missing=missing,bytes=total)))


if __name__ == "__main__":
    main()
