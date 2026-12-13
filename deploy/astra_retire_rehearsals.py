"""One-time removal of superseded November acquisition rehearsals.

Output only counts/digests, except for the explicit private recovery stream.
"""

import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

root = Path("/srv/runr/ops")
focus = root / "employer-focus-20261113"
state = Path("/var/lib/runr/storage-policy")
catalog = Path("/var/lib/runr/customer-candidate-db/backend.sqlite3")
sources = [focus / name for name in ("pre-rollout.sqlite3", "canary.sqlite3")]


def readback():
    saved = {}
    with sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True) as db:
        for path in sources:
            assert path.resolve() == path and path.with_name(path.name + "-wal").stat().st_size == 0
            with sqlite3.connect(path.as_uri() + "?immutable=1", uri=True) as old:
                for table in (
                    "reviews",
                    "application_status_history",
                    "application_packages",
                    "runs",
                    "artifacts",
                    "workspaces",
                    "personalized_job_evaluations",
                    "job_applicant_snapshots",
                    "users",
                ):
                    columns = [row[1] for row in old.execute(f"pragma table_info({table})")]
                    if table == "users":
                        columns = ["user_id"]
                    query = f"SELECT {','.join(columns)} FROM {table}"
                    assert not set(old.execute(query)).difference(db.execute(query)), table
                # Preserve the paid outputs by semantic hash, without retaining
                # any customer, secret, application or full-crawl tables.
                for table in ("job_description_intelligence", "job_filter_intelligence"):
                    cols = [row[1] for row in old.execute(f"pragma table_info({table})")]
                    query = f"SELECT {','.join(cols)} FROM {table} ORDER BY version_id"
                    live = {hashlib.sha256(json.dumps(row).encode()).digest() for row in db.execute(query)}
                    for row in old.execute(query):
                        record = dict(zip(cols, row))
                        if table == "job_description_intelligence" and record["provider"] != "openrouter":
                            continue
                        key = hashlib.sha256(json.dumps(row).encode()).digest()
                        if key not in live:
                            saved[(table, key)] = record
    raw = json.dumps([[k[0], v] for k, v in sorted(saved.items())], sort_keys=True, separators=(",", ":")).encode()
    assert len(raw) < 128 << 20
    return raw, len(saved)


def targets():
    paths = []
    for path in sources:
        paths.extend([path, Path(str(path) + "-wal"), Path(str(path) + "-shm")])
    paths.append(focus / "pre-rollout.sqlite3.incomplete-1794569230")
    for base in (
        focus / "exact-url-verification",
        focus / "canary-evidence",
        root / "basf-shared-collector-20261115",
        root / "job-quality-20261113",
    ):
        paths.extend(
            p
            for p in base.rglob("*")
            if p.name in ("cache", "raw_records")
            and "availability-rounds" not in p.parts
            and "priority-additions" not in p.parts
            and p.is_dir()
        )
    paths.append(focus / "source-validation")
    paths = [p for p in paths if not any(parent in paths for parent in p.parents)]
    units = [
        r.split()[0]
        for r in subprocess.check_output(
            ["systemctl", "list-unit-files", "runr*.service", "--no-legend"], text=True
        ).splitlines()
        if r.strip()
    ]
    refs = subprocess.check_output(
        ["systemctl", "show", *units, "-p", "WorkingDirectory,ExecStart,EnvironmentFiles"], text=True
    )
    with sqlite3.connect("file:/srv/runr/state/priority-employers.sqlite3?mode=ro", uri=True) as registry:
        refs += "\n".join(
            r[0] for r in registry.execute("select evidence_file from priority_employers where evidence_file!=''")
        )
    for proc in Path("/proc").glob("[0-9]*"):
        for link in (proc / "cwd", *(proc / "fd").glob("*")):
            try:
                refs += str(link.readlink()) + "\n"
            except OSError:
                pass
    total = 0
    for p in paths:
        assert p.resolve() == p and root in p.parents and str(p) not in refs, p.name
        for f in [p, *p.rglob("*")]:
            assert not f.is_symlink() and (f.is_file() or f.is_dir())
            assert f.stat().st_mtime < 1796083200
            if f.is_file() and f != p:
                assert f.suffix in (".json", ".jsonl", ".html", ".txt", ".csv", ".gz"), f.suffix
            total += f.stat().st_blocks * 512
    return paths, total


def main():
    assert sys.version_info[:3] == (3, 12, 7) and __debug__
    proof = json.loads((state / "recovery-verified.json").read_text())
    assert proof["full_offhost_readback_verified"] and 0 <= time.time() - proof["verified_at"] < 86400
    raw, count = readback()
    if sys.argv[1:] == ["--stream"]:
        sys.stdout.buffer.write(gzip.compress(raw, mtime=0))
        return
    paths, total = targets()
    digest = hashlib.sha256(raw).hexdigest()
    print(json.dumps(dict(allocated=total, targets=len(paths), private_records=count, digest=digest)), flush=True)
    if sys.argv[1:] == ["--apply", digest, str(total)]:
        before = shutil.disk_usage(root).free
        for p in paths:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
        print("free_delta", shutil.disk_usage(root).free - before)
    elif sys.argv[1:]:
        raise ValueError("recovery readback or manifest changed")


if __name__ == "__main__":
    main()
