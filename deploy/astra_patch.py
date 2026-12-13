"""Install a scoped, immutable patch over an Astra acquisition release."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

action,sha,base,unit,*files=sys.argv[1:]
assert re.fullmatch('[a-f0-9]{40}',sha)
assert re.fullmatch('astra-(acquisition-publisher|priority-employer|job-availability|acq|job-descriptions|storage-policy-files|storage-policy-database|producer-retention|storage-policy-objects)-[a-f0-9]{12}',base)
assert unit in ('producer-retention','job-lifecycle','catalog-storage-maintenance','job-descriptions','acquisition-publisher','job-availability','priority-employer',
                'storage-policy-files','storage-policy-database','storage-policy-objects')
root=Path(__file__).resolve().parents[1]
src=Path('/srv/runr/releases')/base
dest=src.parent/('astra-'+unit+'-'+sha[:12])
conf=Path('/etc/systemd/system')/('runr-'+unit+'.service.d')/('z'*(96 if base in ('astra-storage-policy-database-5dc70bfcece4','astra-job-descriptions-5fa869753ba6','astra-acquisition-publisher-f93a7ba4ecda') else 95 if base=='astra-storage-policy-objects-7124ec68f227' else 94 if base=='astra-priority-employer-b273f14f6d71' else 93 if base=='astra-priority-employer-3f11de7a030d' else 92 if base=='astra-priority-employer-38e99fee655d' else 91 if base=='astra-priority-employer-e7e6fa36bca9' else 90 if base=='astra-priority-employer-603747d46d76' else 89 if base=='astra-priority-employer-86d6d95663b4' else 88 if base in ('astra-priority-employer-9a1a61dd4d49','astra-job-availability-9a1a61dd4d49') else 87 if base in ('astra-priority-employer-5734ae393edc','astra-storage-policy-database-66f11ddb59b5') else 86 if base in ('astra-storage-policy-files-66f11ddb59b5','astra-priority-employer-66f11ddb59b5','astra-storage-policy-database-6fc7da2a6893','astra-job-descriptions-1339e2e428f6') else 85 if not base.startswith('astra-acq-') else 84)+'-astra.conf')
unit='runr-'+unit+'.service'
def prop(name):
    return subprocess.check_output(['systemctl','show',unit,'-p',name,'--value'],text=True).strip()
def run(*args):
    subprocess.run(args,check=True)
if action=='rollback':
    assert str(dest) in conf.read_text()
    conf.unlink()
    run('systemctl','daemon-reload')
    assert prop('WorkingDirectory')==str(src)
elif action=='install':
    assert prop('WorkingDirectory')==str(src) and not conf.exists() and not dest.exists()
    run('cp','-al',str(src),str(dest))
    manifest={'commit':sha,'base_release':str(src),'files':{}}
    for name in files:
        assert name.startswith(('scripts/','backend/')) and name.endswith('.py')
        target=dest/name
        assert target.resolve().is_relative_to(dest)
        body=(root/name).read_bytes()
        compile(body,name,'exec')
        target.unlink(missing_ok=True)
        target.write_bytes(body)
        manifest['files'][name]=hashlib.sha256(body).hexdigest()
    marker=dest/'storage-policy-overlay.json'
    marker.unlink()
    marker.write_text(json.dumps(manifest))
    release=dest/'astra-patch.env'
    release.unlink(missing_ok=True)
    release.write_text('RUNR_RELEASE_COMMIT='+sha+'\nRENDER_GIT_COMMIT='+sha+'\n')
    if 'backend/acquisition/transport_cooldowns.py' in files or (src/'astra-patch.env').is_file() and 'RUNR_TRANSPORT_COOLDOWNS=' in (src/'astra-patch.env').read_text():
        with release.open('a') as stream:
            stream.write('RUNR_TRANSPORT_COOLDOWNS=/srv/runr/state/astra-transport-cooldowns.sqlite3\n')
    conf.write_text(f'[Service]\nWorkingDirectory={dest}\nEnvironmentFile={release}\n')
    if unit=='runr-job-descriptions.service' and base=='astra-job-descriptions-5fa869753ba6':
        with conf.open('a') as stream:
            stream.write('ExecStart=\nExecStart=/usr/bin/flock -E 75 -n /srv/runr/state/description-worker.lock /opt/runr/.venv/bin/python scripts/process_catalog_enrichment.py --focus-only --workers 4 --max-jobs 512 --runtime-seconds 900 --monthly-budget 5 --ledger /srv/runr/state/nemo-enrichment-usage.sqlite3\n')
    run('systemctl','daemon-reload')
    if prop('WorkingDirectory')!=str(dest):
        conf.unlink()
        run('systemctl','daemon-reload')
        raise RuntimeError('override rejected')
    print(manifest)
else:raise ValueError(action)
