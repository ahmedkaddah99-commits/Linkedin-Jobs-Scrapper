"""Idempotent root installer for the committed storage policy and daily backups."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import re


def write(path,text,mode=0o644):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.new');temporary.write_text(text);temporary.chmod(mode);temporary.replace(path)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release',type=Path,required=True)
    parser.add_argument('--enable',action='store_true')
    args=parser.parse_args()
    if os.geteuid()!=0:raise RuntimeError('root installer required')
    release=args.release.resolve()
    if release.parent!=Path('/srv/runr/releases'):raise ValueError('installed release path required')
    sys.path.insert(0,str(release))
    from backend.acquisition.catalog_storage_policy import effective_service_environment
    state=Path('/var/lib/runr/storage-policy');state.mkdir(mode=0o750,exist_ok=True)
    lock=Path('/srv/runr/state/catalog-storage-policy.lock');lock.touch(exist_ok=True)
    import grp
    os.chown(lock,0,grp.getgrnam('runr-database').gr_gid);lock.chmod(0o660)
    env=Path('/etc/runr/storage-policy.env')
    settings='RUNR_CATALOG_MAINTENANCE_LOCK='+str(lock)+'\n'
    overlay=release/'storage-policy-overlay.json'
    if overlay.exists():
        commit=json.loads(overlay.read_text())['source_commit']
        from backend.repositories.sqlite_migrations import current_migration_head
        settings+='RUNR_MIGRATION_HEAD='+current_migration_head()+'\n'
        for key in ('RUNR_RELEASE_COMMIT','RENDER_GIT_COMMIT'):settings+=key+'='+commit+'\n'
        for key in ('RUNR_RELEASE_BRANCH','RENDER_GIT_BRANCH'):settings+=key+'=fix/persistent-storage-retention-20261201\n'
    write(env,settings,0o640)
    os.chown(env,0,grp.getgrnam('runr-database').gr_gid)
    for name in ('storage_backup.py','check-storage-headroom.py'):
        shutil.copy2(release/'deploy'/name,Path('/opt/runr-ops')/name)
        (Path('/opt/runr-ops')/name).chmod(0o755)
    # Retired duplicate runtimes cannot wake up after reboot or a target restart.
    retired=('runr-worker','runr-api','runr-acquisition-worker','runr-acquisition-cycle','runr-acquisition-export')
    for name in retired:
        write('/etc/systemd/system/'+name+'.service.d/zzzzzzzzzzzzzzzzzzzzzz-storage-policy.conf',
              '[Unit]\nConditionPathExists=/etc/runr/allow-retired-runtime\n')
        subprocess.run(['systemctl','disable','--now',name+'.service'],check=False,capture_output=True)
        subprocess.run(['systemctl','disable','--now',name+'.timer'],check=False,capture_output=True)
    for name in ('runr-priority-employer','runr-job-availability','runr-acquisition-manifest-refresh'):
        write('/etc/systemd/system/'+name+'.service.d/zzzzzzzzzzzzzzzzzzzzzz-headroom.conf',
              '[Service]\nExecCondition=/opt/runr/.venv/bin/python /opt/runr-ops/check-storage-headroom.py\n')
    units=subprocess.check_output(['systemctl','list-unit-files','--no-legend','runr*.service'],text=True)
    for unit in [line.split()[0] for line in units.splitlines() if line.split()]:
        if any(word in unit for word in ('api','worker','publisher','priority-employer','job-description','catalog-publication')):
            write('/etc/systemd/system/'+unit+'.d/zzzzzzzzzzzzzzzzzzzzzz-storage-policy.conf',
                  '[Service]\nEnvironmentFile='+str(env)+'\nReadWritePaths=/srv/runr/state\n')
    for mode,interval in [('database','15min'),('objects','15min'),('files','1h')]:
        name='runr-storage-policy-'+mode
        command='/opt/runr/.venv/bin/python scripts/maintain_storage_policy.py '+mode+' --db /var/lib/runr/customer-candidate-db/backend.sqlite3 --apply --max-seconds '+('20' if mode=='objects' else '120')
        write('/etc/systemd/system/'+name+'.service',
            '[Unit]\nDescription=Runr bounded '+mode+' storage retention\nAfter=network-online.target\n'
            '[Service]\nType=oneshot\nUser=root\nWorkingDirectory='+str(release)+'\nEnvironmentFile='+str(env)+
            '\nExecStart='+command+'\nTimeoutStartSec=1200\nNice=15\nCPUQuota=100%\nMemoryMax=2G\nUMask=0077\n'
            'NoNewPrivileges=true\nProtectHome=true\nProtectSystem=strict\nReadWritePaths=/var/lib/runr /srv/runr\n')
        write('/etc/systemd/system/'+name+'.timer',
            '[Unit]\nDescription=Runr persistent '+mode+' retention schedule\n[Timer]\nOnBootSec=5min\nOnUnitInactiveSec='+interval+
            '\n[Install]\nWantedBy=timers.target\n')
        if args.enable:subprocess.run(['systemctl','enable',name+'.timer'],check=True)
    databases={'app':'/var/lib/runr/customer-candidate-db/backend.sqlite3'}
    for role in ('linkedin','employer'):
        configuration=effective_service_environment('runr-acquisition-'+role+'.service')
        name=configuration.get('RUNR_'+role.upper()+'_STATE_DB','')
        if name and Path(name).is_file():databases[role]=str(Path(name).resolve())
    registry=Path('/srv/runr/state/priority-employers.sqlite3')
    if registry.exists():databases['registry']=str(registry)
    write('/etc/runr/storage-backup-databases.json',json.dumps(databases,indent=2),0o600)
    for name in ('runr-customer-backup','runr-acquisition-backup'):
        write('/etc/systemd/system/'+name+'.service.d/zzzzzzzzzzzzzzzzzzzzzz-storage-policy.conf',
            '[Service]\nUser=root\nGroup=root\nWorkingDirectory='+str(release)+
            '\nExecStart=\nExecStart=/opt/runr/.venv/bin/python /opt/runr-ops/storage_backup.py create --all\n'
            'ReadWritePaths=/var/lib/runr/storage-policy\nTimeoutStartSec=10800\n')
    # One combined daily timer owns all four SQLite recovery sets.
    subprocess.run(['systemctl','disable','--now','runr-acquisition-backup.timer'],check=True)
    write('/etc/systemd/system/runr-customer-backup.timer',
          '[Unit]\nDescription=Runr daily application and source backups\n[Timer]\nOnCalendar=*-*-* 03:30:00 UTC\nPersistent=true\nRandomizedDelaySec=120\n[Install]\nWantedBy=timers.target\n')
    write('/etc/systemd/journald.conf.d/runr-storage-policy.conf',
          '[Journal]\nSystemMaxUse=256M\nRuntimeMaxUse=64M\nMaxRetentionSec=7day\n')
    for name in ('rsyslog','nginx'):
        path=Path('/etc/logrotate.d')/name
        if not path.exists():continue
        original=path.read_text()
        backup=Path('/etc/runr')/(name+'-logrotate.before-storage-policy')
        if not backup.exists():write(backup,original)
        bounded=re.sub(r'(?m)^\s*(?:daily|weekly|monthly|rotate\s+\d+|maxage\s+\d+|maxsize\s+\S+)\s*$', '',original)
        bounded=bounded.replace('{','{\n\tdaily\n\trotate 7\n\tmaxage 7\n\tmaxsize 4M',1)
        write(path,bounded)
    write('/etc/systemd/system/logrotate.timer.d/runr-storage-policy.conf',
          '[Timer]\nOnCalendar=\nOnCalendar=hourly\nPersistent=true\n')
    subprocess.run(['systemctl','daemon-reload'],check=True)
    subprocess.run(['logrotate','--debug','/etc/logrotate.conf'],check=True,capture_output=True)
    subprocess.run(['systemctl','restart','systemd-journald','logrotate.timer'],check=True)
    if args.enable:
        subprocess.run(['systemctl','enable','--now','runr-customer-backup.timer',
            *['runr-storage-policy-'+m+'.timer' for m in ('database','objects','files')]],check=True)
    print(json.dumps({'installed':str(release),'backup_roles':list(databases),'retention_enabled':args.enable}),flush=True)


if __name__=='__main__':main()
