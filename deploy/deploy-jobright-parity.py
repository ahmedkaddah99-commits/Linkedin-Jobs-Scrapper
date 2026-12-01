"""Install a reviewed, hashed frontend/API overlay while preserving the active runtime.

Run on the VPS with its Python 3.12.7 venv as root: script ARCHIVE SHA256.
The archive manifest records the exact source commit and expected live base hashes.
No migrations, workers, acquisition, billing configuration or real account edits.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import urlopen

PYTHON = '/opt/runr/.venv/bin/python'
SERVICE = 'runr-api-candidate.service'
CONFIG = Path('/etc/nginx/sites-available/runr-public')


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.parity-')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def ready(port):
    for _ in range(30):
        try:
            with urlopen(f'http://127.0.0.1:{port}/health/ready', timeout=4) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError(f'API readiness did not converge on {port}')


def main():
    assert os.geteuid() == 0
    assert sys.version_info[:3] == (3, 12, 7)
    archive = Path(sys.argv[1]).resolve()
    assert re.fullmatch('[a-f0-9]{64}', sys.argv[2]) and sha(archive) == sys.argv[2]
    operations = Path('/srv/runr/ops')
    operations.mkdir(exist_ok=True)
    with (operations / 'frontend-deployment.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy(archive, operations)


def deploy(archive, operations):
    stage = Path(tempfile.mkdtemp(prefix='parity-package-', dir=operations))
    stage.chmod(0o755)
    with tarfile.open(archive, 'r:gz') as package:
        members = package.getmembers()
        for member in members:
            assert member.isfile() or member.isdir(), 'Links/devices are forbidden in release package'
            assert (stage / member.name).resolve().is_relative_to(stage)
        package.extractall(stage, filter='data')
    for path in stage.rglob('*'):
        path.chmod(0o755 if path.is_dir() else 0o644)
    manifest = json.loads((stage / 'manifest.json').read_text())
    commit = manifest['commit']
    assert re.fullmatch('[a-f0-9]{40}', commit)
    release = Path('/srv/runr/releases') / f'jobright-parity-{commit[:12]}'
    assert not release.exists()
    evidence = operations / f'jobright-parity-{commit[:12]}'
    evidence.mkdir()
    baseline = Path(run('systemctl', 'show', SERVICE, '-p', 'WorkingDirectory', '--value'))
    assert baseline.is_relative_to('/srv/runr/releases') and baseline.is_dir()
    assert str(baseline) == manifest['baseline_root'], 'Active runtime changed; rebase deployment package'
    initial_pid = run('systemctl', 'show', SERVICE, '-p', 'MainPID', '--value')
    assert int(initial_pid) > 0
    environment = dict(item.split('=', 1) for item in Path(f'/proc/{initial_pid}/environ').read_text().split('\0') if '=' in item)
    assert Path(environment['RUNR_DATA_DIR']).is_absolute(), 'Production data must stay outside the release clone'
    for key in ('NOTIFY_SOCKET', 'INVOCATION_ID', 'JOURNAL_STREAM', 'LISTEN_PID', 'LISTEN_FDS'):
        environment.pop(key, None)
    for relative, expected in manifest['baseline_hashes'].items():
        path = baseline / relative
        assert path.resolve().is_relative_to(baseline)
        assert (sha(path) if path.exists() else None) == expected, f'Runtime drift: {relative}'
    for relative, expected in manifest['files'].items():
        assert sha(stage / relative) == expected, f'Package hash mismatch: {relative}'
    dist = stage / 'frontend/dist'
    assert json.loads((dist / 'runr-release.json').read_text())['commit'] == commit
    assert json.loads((dist / 'runr-build-config.json').read_text()) == {'jobs': {'dataMode': 'real', 'replaceLegacyJobsNav': True}}
    assert 'e2e-token' not in ''.join(p.read_text() for p in (dist / 'assets').glob('*.js'))
    nginx_before = CONFIG.read_bytes()
    current_dist = re.search(rb'^\s*root\s+([^;]+);', nginx_before, re.M).group(1).decode()
    assert current_dist.startswith('/srv/runr/releases/') and current_dist.endswith('/frontend/dist')
    run('cp', '-al', str(baseline), str(release))
    # Replace hardlinked files atomically, never write through to the active baseline.
    for relative in manifest['api_files']:
        target = release / relative
        assert target.parent.resolve().is_relative_to(release) and not target.is_symlink()
        atomic(target, (stage / relative).read_bytes())
    frontend = release / 'frontend/dist'
    assert frontend.resolve().is_relative_to(release) and not frontend.is_symlink()
    shutil.rmtree(frontend)
    shutil.copytree(dist, frontend)
    shutil.copy2(stage / 'manifest.json', evidence / 'manifest.json')
    atomic(evidence / 'nginx-before.conf', nginx_before)
    account = pwd.getpwnam('runr')
    alert_dir = Path('/srv/runr/job-alerts')
    alert_dir.mkdir(exist_ok=True, mode=0o700)
    os.chown(alert_dir, account.pw_uid, account.pw_gid)
    secret_file = Path('/etc/runr/jobright-parity.env')
    secret_data = secret_file.read_bytes() if secret_file.exists() else b''
    if b'RUNR_ALERT_UNSUBSCRIBE_SECRET=' not in secret_data:
        import secrets
        secret_data += f'\nRUNR_ALERT_UNSUBSCRIBE_SECRET={secrets.token_hex(32)}\n'.encode()
    if b'RUNR_JOB_ALERTS_DB=' not in secret_data:
        secret_data += b'RUNR_JOB_ALERTS_DB=/srv/runr/job-alerts/customer-job-alerts.sqlite3\n'
    environment.update(dict(line.split('=', 1) for line in secret_data.decode().splitlines() if '=' in line and not line.startswith('#')))
    environment['PORT'] = '18002'
    environment['RUNR_API_HOST'] = '127.0.0.1'
    def become_runr():
        os.initgroups('runr', account.pw_gid)
        os.setgid(account.pw_gid)
        os.setuid(account.pw_uid)
    with (evidence / 'staging-api.log').open('wb') as log:
        process = subprocess.Popen([str(release / 'deploy/start.sh'), 'api'], cwd=release, env=environment,
                                   stdout=log, stderr=subprocess.STDOUT, preexec_fn=become_runr)
        try:
            ready(18002)
            assert process.poll() is None
            subprocess.run([PYTHON, str(stage / 'deploy/verify-jobright-parity.py'), 'http://127.0.0.1:18002/v1'],
                           cwd=release, env={**environment, 'PYTHONPATH': str(release)}, check=True,
                           stdout=(evidence / 'staging-smoke.json').open('w'), preexec_fn=become_runr)
        finally:
            process.terminate()
            try: process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait()
    assert CONFIG.read_bytes() == nginx_before
    assert run('systemctl', 'show', SERVICE, '-p', 'MainPID', '--value') == initial_pid
    for relative, expected in manifest['baseline_hashes'].items():
        path = baseline / relative
        assert (sha(path) if path.exists() else None) == expected, f'Runtime changed during staging: {relative}'
    dropins = [Path(name).name for name in run('systemctl', 'show', SERVICE, '-p', 'DropInPaths', '--value').split()]
    prefix = 'z' * (max((len(name) - len(name.lstrip('z')) for name in dropins), default=0) + 1)
    override_name = prefix + '-jobright-parity.conf'
    assert all(name < override_name for name in dropins), 'Cannot establish final service override precedence'
    files = {
        Path('/etc/systemd/system/runr-api-candidate.service.d') / override_name:
            f'[Service]\nWorkingDirectory={release}\nExecStart=\nExecStart={release}/deploy/start.sh api\nEnvironmentFile={secret_file}\nEnvironment=RUNR_JOBRIGHT_PARITY_COMMIT={commit}\nReadWritePaths={alert_dir}\n'.encode(),
        Path('/etc/systemd/system/runr-job-alerts.service'): (stage / 'deploy/systemd/runr-job-alerts.service').read_bytes(),
        Path('/etc/systemd/system/runr-job-alerts.timer'): (stage / 'deploy/systemd/runr-job-alerts.timer').read_bytes(),
        secret_file: secret_data,
    }
    env_files = re.findall(r'EnvironmentFiles=(.*?) \(ignore_errors=', run('systemctl', 'show', SERVICE, '-p', 'EnvironmentFiles'))
    assert env_files
    writable = run('systemctl', 'show', SERVICE, '-p', 'ReadWritePaths', '--value')
    assert writable and '\n' not in writable
    timer_override = f'[Service]\nWorkingDirectory={release}\nEnvironmentFile=\n' + ''.join(f'EnvironmentFile={path}\n' for path in env_files) + f'EnvironmentFile={secret_file}\nReadWritePaths=\nReadWritePaths={writable} {alert_dir}\n'
    files[Path('/etc/systemd/system/runr-job-alerts.service.d/runtime.conf')] = timer_override.encode()
    previous = {str(path): path.read_text() if path.exists() else None for path in files}
    atomic(evidence / 'rollback-files.json', json.dumps(previous).encode(), 0o600)
    timer_was_enabled = subprocess.run(['systemctl', 'is-enabled', 'runr-job-alerts.timer'], capture_output=True).returncode == 0
    try:
        for path, data in files.items(): atomic(path, data, 0o600 if path == secret_file else 0o644)
        run('systemctl', 'daemon-reload')
        assert run('systemctl', 'show', SERVICE, '-p', 'WorkingDirectory', '--value') == str(release)
        run('systemctl', 'restart', SERVICE)
        ready(18000)
        atomic(CONFIG, nginx_before.replace(current_dist.encode(), str(frontend).encode()))
        run('nginx', '-t', stderr=subprocess.STDOUT)
        run('systemctl', 'reload', 'nginx')
        environment['PORT'] = '18000'
        subprocess.run([PYTHON, str(stage / 'deploy/verify-jobright-parity.py'), 'https://app.userunr.com/v1'],
                       cwd=release, env={**environment, 'PYTHONPATH': str(release)}, check=True,
                       stdout=(evidence / 'production-smoke.json').open('w'), preexec_fn=become_runr)
        with urlopen('https://app.userunr.com/runr-release.json', timeout=15) as response:
            public = json.load(response)
        assert public['commit'] == commit
        run('systemctl', 'enable', '--now', 'runr-job-alerts.timer')
        run('systemctl', 'start', 'runr-job-alerts.service')
        atomic(evidence / 'release.json', json.dumps({'state':'verified','commit':commit,'runtime_base':str(baseline),'runtime':str(release),'frontend':str(frontend),'public':public,'smtp_configured':bool(environment.get('RUNR_ALERT_SMTP_HOST'))}, indent=2).encode())
        print(json.dumps({'state':'verified','commit':commit,'evidence':str(evidence),'url':'https://app.userunr.com'}))
    except BaseException:
        if not timer_was_enabled: subprocess.run(['systemctl', 'disable', '--now', 'runr-job-alerts.timer'], capture_output=True)
        for name, old in previous.items():
            path = Path(name)
            if old is None: path.unlink(missing_ok=True)
            else: atomic(path, old.encode(), 0o600 if path == secret_file else 0o644)
        atomic(CONFIG, nginx_before)
        run('systemctl', 'daemon-reload')
        run('systemctl', 'restart', SERVICE)
        ready(18000)
        run('nginx', '-t', stderr=subprocess.STDOUT)
        run('systemctl', 'reload', 'nginx')
        raise


if __name__ == '__main__':
    main()
