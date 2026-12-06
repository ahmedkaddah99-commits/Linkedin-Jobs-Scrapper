"""Install the hashed resume upload overlay; retain exact API/worker rollback roots.

Run with the VPS project Python 3.12.7: ARCHIVE SHA256. No environment changes,
migrations, billing changes, acquisition changes or account writes are performed.
"""
import fcntl
import hashlib
import json
import os
import pwd
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import urlopen

API = 'runr-api-candidate.service'
WORKER = 'runr-worker-candidate.service'
CONFIG = Path('/etc/nginx/sites-available/runr-public')


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.upload-', dir=path.parent)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)


def ready(port):
    for _ in range(25):
        try:
            with urlopen(f'http://127.0.0.1:{port}/health/ready', timeout=3) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError('API did not become ready')


def environment(unit):
    pid = command('systemctl', 'show', unit, '-p', 'MainPID', '--value')
    assert int(pid) > 0
    result = dict(item.split('=', 1) for item in Path(f'/proc/{pid}/environ').read_text().split('\0') if '=' in item)
    for key in ('NOTIFY_SOCKET', 'INVOCATION_ID', 'JOURNAL_STREAM', 'LISTEN_PID', 'LISTEN_FDS'):
        result.pop(key, None)
    return result


def main():
    assert os.geteuid() == 0 and sys.version_info[:3] == (3, 12, 7)
    archive = Path(sys.argv[1]).resolve()
    assert re.fullmatch('[a-f0-9]{64}', sys.argv[2]) and digest(archive) == sys.argv[2]
    with Path('/srv/runr/ops/frontend-deployment.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy(archive)


def deploy(archive):
    stage = Path(tempfile.mkdtemp(prefix='resume-upload-', dir='/srv/runr/ops'))
    stage.chmod(0o755)
    with tarfile.open(archive) as package:
        for member in package.getmembers():
            assert member.isfile() or member.isdir()
            assert (stage / member.name).resolve().is_relative_to(stage)
        package.extractall(stage, filter='data')
    for path in stage.rglob('*'):
        path.chmod(0o755 if path.is_dir() else 0o644)
    manifest = json.loads((stage / 'manifest.json').read_text())
    commit = manifest['commit']
    assert re.fullmatch('[a-f0-9]{40}', commit)
    for name, expected in manifest['files'].items():
        assert digest(stage / name) == expected, name
    for unit, baseline in manifest['baselines'].items():
        assert command('systemctl', 'show', unit, '-p', 'WorkingDirectory', '--value') == baseline['root']
        for name, expected in baseline['files'].items():
            assert digest(Path(baseline['root']) / name) == expected, 'Live source drift: ' + name
    nginx_before = CONFIG.read_bytes()
    current_frontend = re.search(rb'^\s*root\s+([^;]+);', nginx_before, re.M).group(1).decode()
    assert current_frontend == manifest['frontend_baseline']
    dist = stage / 'frontend/dist'
    assert json.loads((dist / 'runr-release.json').read_text())['commit'] == commit
    assert 'e2e-token' not in ''.join(p.read_text() for p in (dist / 'assets').glob('*.js'))
    assert json.loads((dist / 'runr-build-config.json').read_text()) == {'jobs': {'dataMode': 'real', 'replaceLegacyJobsNav': True}}
    environments = {unit: environment(unit) for unit in (API, WORKER)}
    assert all(Path(env['RUNR_DATA_DIR']).is_absolute() and not env['RUNR_DATA_DIR'].startswith('/srv/runr/releases/') for env in environments.values())
    account = pwd.getpwnam('runr')
    def become_runr():
        os.initgroups('runr', account.pw_gid)
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    releases, overrides = {}, {}
    for unit, label, files in ((API, 'api', ['backend/api/routes/documents.py', 'backend/api/server.py']), (WORKER, 'worker', ['backend/storage/s3.py'])):
        baseline = Path(manifest['baselines'][unit]['root'])
        assert baseline.is_relative_to('/srv/runr/releases')
        release = Path('/srv/runr/releases') / f'resume-upload-{label}-{commit[:12]}'
        assert not release.exists()
        command('cp', '-al', str(baseline), str(release))
        for name in files:
            target = release / name
            assert target.resolve().is_relative_to(release) and not target.is_symlink()
            atomic(target, (stage / name).read_bytes())
        releases[unit] = release
        previous = command('systemctl', 'show', unit, '-p', 'DropInPaths', '--value').split()
        prefix = 'z' * (max((len(Path(p).name) - len(Path(p).name.lstrip('z')) for p in previous), default=0) + 1)
        override = Path('/etc/systemd/system') / f'{unit}.d' / f'{prefix}-resume-upload.conf'
        assert not override.exists() and all(Path(p).name < override.name for p in previous)
        overrides[unit] = override
    # Use the API's already verified source storage module in the worker. A
    # scoped write/read/delete proves the signed metadata survives the proxy.
    probe = '''import os,secrets
from backend.storage import create_object_storage
storage=create_object_storage(os.environ)
key='private/ops/cv-upload-probe/'+secrets.token_hex(12)+'.docx'
body=b'resume upload signed metadata probe'
try:
 storage.put(key,body,content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',metadata={'asset_id':'probe','user_id':'probe'})
 assert storage.get(key)==body
finally:
 storage.delete(key)
print('storage_roundtrip_passed')
'''
    subprocess.run(['/opt/runr/.venv/bin/python', '-c', probe], cwd=releases[WORKER], env={**environments[WORKER], 'PYTHONPATH': str(releases[WORKER])}, preexec_fn=become_runr, check=True)
    # Staging uses the real runtime configuration with only an isolated listen port.
    with (stage / 'staging-api.log').open('wb') as log:
        process = subprocess.Popen([str(releases[API] / 'deploy/start.sh'), 'api'], cwd=releases[API], env={**environments[API], 'PORT': '18003', 'RUNR_API_HOST': '127.0.0.1'}, stdout=log, stderr=subprocess.STDOUT, preexec_fn=become_runr)
        try:
            ready(18003)
            assert process.poll() is None
        finally:
            process.terminate()
            try: process.wait(timeout=15)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
    frontend_release = Path('/srv/runr/releases') / f'resume-upload-frontend-{commit[:12]}'
    assert not frontend_release.exists()
    frontend = frontend_release / 'frontend/dist'
    frontend.parent.mkdir(parents=True, mode=0o755)
    command('cp', '-a', str(dist), str(frontend))
    receipt = {'commit': commit, 'previous_api': manifest['baselines'][API]['root'], 'previous_worker': manifest['baselines'][WORKER]['root'], 'previous_frontend': current_frontend, 'api': str(releases[API]), 'worker': str(releases[WORKER]), 'frontend': str(frontend), 'state': 'staged'}
    atomic(stage / 'receipt.json', json.dumps(receipt, indent=2).encode())
    try:
        assert CONFIG.read_bytes() == nginx_before
        for unit, label in ((API, 'api'), (WORKER, 'worker --no-auto-retry')):
            assert command('systemctl', 'show', unit, '-p', 'WorkingDirectory', '--value') == manifest['baselines'][unit]['root']
            release = releases[unit]
            atomic(overrides[unit], f'[Service]\nWorkingDirectory={release}\nExecStart=\nExecStart={release}/deploy/start.sh {label}\n'.encode())
        command('systemctl', 'daemon-reload')
        command('systemctl', 'restart', API, WORKER)
        ready(18000)
        assert command('systemctl', 'is-active', WORKER) == 'active'
        atomic(CONFIG, nginx_before.replace(current_frontend.encode(), str(frontend).encode()))
        command('nginx', '-t')
        command('systemctl', 'reload', 'nginx')
        for attempt in range(20):
            with urlopen(f'https://app.userunr.com/runr-release.json?verify={commit}-{attempt}', timeout=10) as response:
                if json.load(response)['commit'] == commit:
                    break
            time.sleep(1)
        else:
            raise RuntimeError('Public frontend did not converge to the selected revision')
        receipt['state'] = 'deployed-awaiting-browser-upload-verification'
        atomic(stage / 'receipt.json', json.dumps(receipt, indent=2).encode())
        print(json.dumps({**receipt, 'receipt': str(stage / 'receipt.json')}))
    except BaseException:
        for override in overrides.values(): override.unlink(missing_ok=True)
        atomic(CONFIG, nginx_before)
        command('systemctl', 'daemon-reload')
        command('systemctl', 'restart', API, WORKER)
        ready(18000)
        command('nginx', '-t')
        command('systemctl', 'reload', 'nginx')
        raise


if __name__ == '__main__':
    main()
