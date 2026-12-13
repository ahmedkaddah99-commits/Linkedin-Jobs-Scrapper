"""Recover exact content-addressed envelopes from pre-compaction SQL dumps.
Parse data literals only. Never execute SQL from the dump.
"""

import gzip
import json
import hashlib
from pathlib import Path
import re
import sys
import io

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.acquisition.storage_evidence import _semantic_payload


def scan(path, wanted, output):
    found = tried = matched = 0
    fields = []
    literal = re.compile(rb"'((?:[^']|'')*)'|(?:NULL|[-0-9.]+)")
    starting = False
    with gzip.open(path) as raw:
        for line in io.BufferedReader(raw, buffer_size=4 << 20):
            if line.startswith(b"CREATE TABLE") and b"job_source_observations " in line[:100]:
                starting = True
                continue
            if starting:
                if line.rstrip().endswith(b";"):
                    starting = False
                    print(path.name, "columns", fields, flush=True)
                elif line.strip():
                    fields.append(line.strip().split()[0].strip(b'"').decode())
                continue
            if not line.startswith(
                (b"INSERT INTO job_source_observations ", b'INSERT INTO "job_source_observations" ')
            ):
                if tried and line.startswith(b"INSERT INTO "):
                    break
                continue
            tried += 1
            if b"VALUES('" not in line[:100]:
                continue
            data = line.split(b"VALUES(", 1)[1]
            obs = data.split(b"'", 2)[1].decode()
            digest = wanted.get(obs)
            if not digest or (output / digest).exists():
                continue
            matched += 1
            if len(line) > 64 << 20:
                continue
            values = [(m[1] or b"").replace(b"''", b"'") for m in literal.finditer(data)]
            row = dict(zip(fields, values))
            if not row.get("payload_json"):
                continue
            try:
                payload = json.loads(row["payload_json"])
                raw_payload = json.loads(row.get("raw_payload_json") or b"{}")
            except (ValueError, UnicodeError):
                continue
            normalized = _semantic_payload(payload)
            for original in (raw_payload, payload.get("source_raw_payload"), normalized, payload):
                if not original:
                    continue
                envelope = dict(schema_version=1, payload=normalized, raw_payload=original)
                body = json.dumps(
                    envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
                ).encode()
                if hashlib.sha256(body).hexdigest() == digest:
                    (output / digest).write_bytes(gzip.compress(body, compresslevel=9, mtime=0))
                    found += 1
                    break
    print(path.name, "observations", tried, "matched", matched, "recovered", found, flush=True)


if __name__ == "__main__":
    root = Path.home() / "Runr Backups/astra"
    wanted = json.loads((root / "recovery-map.json").read_text())["job_source_observations"]
    if not all(re.fullmatch("[a-f0-9]{64}", v) for v in wanted.values()):
        raise ValueError("invalid digest")
    output = root / "recovered"
    output.mkdir(exist_ok=True)
    for path in (Path.home() / "Runr-Historical-Archives/backups/private/catalog/backups").rglob("*.sql.gz"):
        scan(path, wanted, output)
