"""Install the verified late-event fix on the existing API and worker bases."""

from pathlib import Path
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import time
import urllib.request

action, sha = sys.argv[1:]
assert __debug__ and sys.version_info[:3] == (3, 12, 7) and re.fullmatch("[a-f0-9]{40}", sha)
root = Path(__file__).resolve().parents[1]
base = Path("/srv/runr/releases")
catalog = Path("/var/lib/runr/customer-candidate-db/backend.sqlite3")
python = "/opt/runr/.venv/bin/python"


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def show(unit, key):
    return subprocess.check_output(["systemctl", "show", unit, "-p", key, "--value"], text=True).strip()


def restart(unit, expected):
    run("systemctl", "daemon-reload")
    run("systemctl", "restart", unit)
    for _ in range(35):
        try:
            pid = show(unit, "MainPID")
            if pid != "0" and Path("/proc", pid, "cwd").resolve() == expected and show(unit, "ActiveState") == "active":
                if unit == "runr-api-candidate.service":
                    for endpoint in ("live", "ready"):
                        with urllib.request.urlopen("http://127.0.0.1:18000/health/" + endpoint, timeout=2) as res:
                            assert res.status == 200
                return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError(unit + " not healthy")


def patch(role):
    unit = "runr-" + role + "-candidate.service"
    src = base / ("astra-" + role + "-fff855b62d2e")
    dest = base / ("astra-" + role + "-" + sha[:12])
    conf = Path("/etc/systemd/system", unit + ".d", "z" * 84 + "-astra.conf")
    if action == "rollback":
        assert str(dest) in conf.read_text()
        conf.unlink()
        restart(unit, src)
        return
    assert (
        action == "install" and not conf.exists() and not dest.exists() and show(unit, "WorkingDirectory") == str(src)
    )
    if role == "worker":
        with sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True) as db:
            assert not db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running') LIMIT 1").fetchone()
    run("cp", "-al", str(src), str(dest))
    manifest = {"commit": sha, "base_release": str(src), "files": {}}

    def install(name, body):
        path = dest / name
        assert path.resolve().is_relative_to(dest)
        if name.endswith(".py"):
            compile(body, name, "exec")
        path.unlink(missing_ok=True)
        path.write_bytes(body)
        manifest["files"][name] = hashlib.sha256(body).hexdigest()

    filename = "backend/repositories/sqlite_acquisition.py"
    assert (
        hashlib.sha256((src / filename).read_bytes()).hexdigest()
        == "87eceefab11c89d9cd96572451c4ad1c2c0e35b5134fa704019531f3fde3059b"
    )
    install(filename, (root / filename).read_bytes())
    # Keep independently released customer behavior. Only the worker lacks v4.
    service = "backend/application/personalized_jobs_service.py"
    body = (src / service).read_bytes()
    if role == "worker":
        old = b'"runr_description_nemo_v3"}'
        assert body.count(old) == 1
        install(service, body.replace(old, b'"runr_description_nemo_v3", "runr_description_nemo_v4"}'))
    assert b'"runr_description_nemo_v4"' in (dest / service).read_bytes()
    install("astra-patch.env", f"RUNR_RELEASE_COMMIT={sha}\nRENDER_GIT_COMMIT={sha}\n".encode())
    install("storage-policy-overlay.json", json.dumps(manifest).encode())
    args = "api" if role == "api" else "worker --no-auto-retry"
    conf.write_text(
        f"[Service]\nWorkingDirectory={dest}\nEnvironmentFile={dest}/astra-patch.env\nExecStart=\nExecStart={dest}/deploy/start.sh {args}\n"
    )
    try:
        restart(unit, dest)
        pid = show(unit, "MainPID")
        assert ("RUNR_RELEASE_COMMIT=" + sha).encode() in Path("/proc", pid, "environ").read_bytes().split(b"\0")
        assert str(dest) in show(unit, "ExecStart")
        print(role, pid, manifest, flush=True)
    except BaseException:
        conf.unlink()
        restart(unit, src)
        raise


for role in ("worker", "api"):
    patch(role)
