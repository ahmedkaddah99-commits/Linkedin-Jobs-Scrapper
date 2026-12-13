"""Install the verified Git overlay alongside live bases, preserving each service's configuration."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

action, sha = sys.argv[1:]
if not re.fullmatch('[a-f0-9]{40}',sha) or sys.version_info[:3] != (3,12,7):
    raise SystemExit('Unexpected revision or interpreter')
base=Path('/srv/runr/releases')
root=Path(__file__).resolve().parents[1]
state=Path('/var/lib/runr/storage-policy')
db=Path('/var/lib/runr/customer-candidate-db/backend.sqlite3')
python='/opt/runr/.venv/bin/python'
sources=dict(api='resume-upload-api-b230b76c0266',worker='resume-upload-worker-b230b76c0266',
             acq='storage-policy-acquisition-8199dcf8',web='cv-review-85c8ad31')
units={'api-candidate':'api','worker-candidate':'worker','priority-employer':'acq',
       'acquisition-publisher':'acq','job-availability':'acq','job-descriptions':'acq',
       'storage-policy-files':'acq','storage-policy-database':'acq','storage-policy-objects':'acq'}
nginx=Path('/etc/nginx/sites-available/runr-public')
marker='z'*80+'-astra.conf'
paths={role:base/('astra-'+role+'-'+sha[:12]) for role in sources}
run=lambda *args,**kw:subprocess.run(args,check=True,**kw)
read=lambda *args:subprocess.check_output(args,text=True).strip()
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def replace(path,text):
    temp=path.with_name(path.name+'.astra-tmp')
    temp.write_text(text)
    temp.replace(path)

def stage(role, overlay=None):
    old=base/sources[role]
    dest=paths[role]
    if dest.exists():raise RuntimeError('release exists '+role)
    if role=='web':
        dest.mkdir()
        # Build against the exact locked module tree; keep cache and build writes isolated.
        shutil.copytree(old/'frontend',dest/'frontend',ignore=shutil.ignore_patterns('node_modules','dist'))
        run('chown','-R','runr:runr',str(dest/'frontend'))
        run('cp','-al',str(old/'frontend/node_modules'),str(dest/'frontend/node_modules'))
        for directory in ('docs','backend'):
            run('cp','-a',str(old/directory),str(dest/directory))
        files=['frontend/src/pages/TrackerPage.jsx','frontend/src/pages/appliedJobs.css']
    else:
        run('cp','-al',str(old),str(dest))
        files=[str(p.relative_to(root)) for p in (root/'backend').rglob('*.py')]
        if role=='acq':
            files=[f for f in files if not f.startswith(('backend/profiles/','backend/api/'))]
            files+=['backend/acquisition/portal_LICENSE.txt']
            files+=[str(p.relative_to(root)) for p in (root/'scripts').glob('*.py')]
        else:
            files=[f for f in files if not f.startswith(('backend/connectors/','backend/acquisition/employer_portals','backend/acquisition/xing_queries','backend/acquisition/public_transport','backend/acquisition/successfactors_public','backend/acquisition/employer_rounds'))]
        if role=='worker':
            # The worker does not serve routes and runs an older, separately configured API package.
            files=[f for f in files if not f.startswith(('backend/api/','backend/profiles/'))]
        files+=['deploy/astra_migrate.py']
    hashes={}
    for f in (overlay if overlay is not None else files):
        p=dest/f
        assert p.parent.resolve().is_relative_to(dest)
        p.parent.mkdir(parents=True,exist_ok=True)
        p.unlink(missing_ok=True)
        if overlay is None:
            shutil.copyfile(root/f,p)
        else:
            p.write_bytes(overlay[f])
        p.chmod(0o644)
        hashes[f]=digest(p)
    replace(dest/'storage-policy-overlay.json',json.dumps(dict(base_release=str(old),commit=sha,files=hashes)))
    if role=='web':
        publishable=next(m[0] for p in (old/'frontend/dist/assets').glob('*.js')
                         if (m:=re.search(r'pk_(?:live|test)_[A-Za-z0-9_=\-]+',p.read_text())))
        env=dict(VITE_CLERK_PUBLISHABLE_KEY=publishable,VITE_API_BASE_URL='https://app.userunr.com/v1',
                 VITE_PERSONALIZED_JOBS_EXPERIENCE='1',VITE_PERSONALIZED_JOBS_DATA_MODE='real',
                 VITE_REPLACE_LEGACY_JOBS_NAV='1',VITE_E2E_AUTH='0',VITE_E2E_ADMIN='0',
                 RUNR_RELEASE_COMMIT=sha,RUNR_RELEASE_BRANCH='astra/integration')
        # Preserve the served dependency tree, build as the existing unprivileged user.
        run('sudo','-u','runr','--preserve-env='+','.join(env),'npm','run','test:production-build',
            cwd=dest/'frontend',env={**os.environ,**env},stdout=subprocess.DEVNULL)
        dist=dest/'frontend/dist'
        assert json.loads((dist/'runr-release.json').read_text())['commit']==sha
        assert all('e2e-token' not in p.read_text() for p in (dist/'assets').glob('*.js'))
    else:
        probe='from backend.repositories.sqlite_migrations import current_migration_head; assert current_migration_head()=="084_application_history"; import backend.repositories.sqlite_acquisition'
        probe+='; import scripts.priority_employer_collection, scripts.check_job_availability' if role=='acq' else '; import backend.api.server, backend.repositories.sqlite_personalized_jobs'
        run('sudo','-u','runr-acquisition' if role=='acq' else 'runr',python,'-B','-c',probe,cwd=dest)
    print('staged',role,len(files),flush=True)

def migrate(operation):
    run('sudo','-u','runr',python,'-B','-m','deploy.astra_migrate',operation,str(db),cwd=paths['api'])

def unit_path(name):
    p=Path('/etc/systemd/system')/('runr-'+name+'.d')
    p.mkdir(exist_ok=True)
    return p/marker

def health():
    for _ in range(40):
        try:
            with urllib.request.urlopen('http://127.0.0.1:18000/health/live',timeout=3) as r:
                if r.status==200:return
        except OSError:pass
        time.sleep(2)
    raise RuntimeError('API unhealthy')

def reload_services():
    run('systemctl','daemon-reload')
    run('systemctl','restart','runr-api-candidate')
    health()
    run('systemctl','restart','runr-worker-candidate')
    run('nginx','-t')
    run('systemctl','reload','nginx')

def rollback():
    if str(paths['web']) in nginx.read_text():
        replace(nginx,nginx.read_text().replace(str(paths['web']),str(base/sources['web'])))
    for unit in [u+'.service' for u in units]+['job-availability.timer']:
        conf=unit_path(unit)
        if conf.exists() and sha in conf.read_text():conf.unlink()
    migrate('rollback')
    reload_services()

def activate():
    verified=json.loads((state/'recovery-verified.json').read_text())
    assert verified['full_offhost_readback_verified'] and 0<=time.time()-verified['created_at']<86400
    assert shutil.disk_usage(db).free>8*1024**3
    assert str(base/sources['web']) in nginx.read_text()
    for name,role in units.items():
        unit='runr-'+name+'.service'
        if role=='acq':
            assert read('systemctl','show',unit,'-p','ActiveState','--value') in ('failed','inactive')
        else:
            assert read('systemctl','show',unit,'-p','WorkingDirectory','--value')==str(base/sources[role])
        assert not unit_path(name+'.service').exists()
    for dest in paths.values():
        manifest=json.loads((dest/'storage-policy-overlay.json').read_text())
        assert sha==manifest['commit']
        for f,h in manifest['files'].items():assert digest(dest/f)==h==digest(root/f)
    replace(root/'release.env',f'RUNR_RELEASE_COMMIT={sha}\nRENDER_GIT_COMMIT={sha}\nRUNR_RELEASE_BRANCH=astra/integration\nRENDER_GIT_BRANCH=astra/integration\nRUNR_MIGRATION_HEAD=084_application_history\n')
    migrate('apply')
    try:
        for name,role in units.items():
            dest=paths[role]
            conf=f'# {sha}\n[Service]\nWorkingDirectory={dest}\nEnvironmentFile={root}/release.env\n'
            if role in ('api','worker'):
                args='api' if role=='api' else 'worker --no-auto-retry'
                conf+=f'ExecStart=\nExecStart={dest}/deploy/start.sh {args}\n'
            if name=='priority-employer':
                conf+=f'ExecCondition={python} /opt/runr-ops/check-storage-headroom.py --minimum-free-bytes 10737418240\n'
            replace(unit_path(name+'.service'),conf)
        replace(unit_path('job-availability.timer'),f'# {sha}\n[Timer]\nOnUnitInactiveSec=\nOnBootSec=10min\nOnUnitInactiveSec=10min\n')
        replace(nginx,nginx.read_text().replace(str(base/sources['web']),str(paths['web'])))
        reload_services()
        for name,role in units.items():
            assert read('systemctl','show','runr-'+name,'-p','WorkingDirectory','--value')==str(paths[role])
        for name in ('api','worker'):
            pid=read('systemctl','show','runr-'+name+'-candidate','-p','MainPID','--value')
            assert Path('/proc',pid,'cwd').resolve()==paths[name]
            assert ('RUNR_RELEASE_COMMIT='+sha).encode() in Path('/proc',pid,'environ').read_bytes().split(b'\0')
        print('activated',sha)
    except BaseException:
        rollback()
        raise

def browse_release():
    from astra_browse_overlay import overlay
    sources.update(api='astra-api-f93a7ba4ecda',web='astra-web-fff855b62d2e')
    src=base/sources['api']
    dest=paths['api']
    old=base/sources['web']
    new=paths['web']
    conf=Path('/etc/systemd/system/runr-api-candidate.service.d')/('z'*97+'-astra.conf')
    if action=='browse-stage':
        changes=overlay(src,old)
        stage('api',{f:b for f,b in changes.items() if f.startswith('backend/')})
        stage('web',{f:b for f,b in changes.items() if f.startswith('frontend/')})
        assert any('Browse all jobs' in f.read_text() for f in (new/'frontend/dist/assets').glob('*.js'))
        return
    def reload_api(expected):
        run('systemctl','daemon-reload')
        run('systemctl','restart','runr-api-candidate')
        health()
        pid=read('systemctl','show','runr-api-candidate','-p','MainPID','--value')
        assert Path('/proc',pid,'cwd').resolve()==expected
        with urllib.request.urlopen('http://127.0.0.1:18000/health/ready',timeout=5) as res:
            assert res.status==200
    def switch(before,after):
        text=nginx.read_text()
        assert str(before) in text and str(after) not in text
        replace(nginx,text.replace(str(before),str(after)))
        run('nginx','-t')
        run('systemctl','reload','nginx')
    if action=='browse-rollback':
        assert str(dest) in conf.read_text()
        switch(new,old)
        conf.unlink()
        reload_api(src)
        return
    assert action=='browse-activate' and not conf.exists()
    assert read('systemctl','show','runr-api-candidate','-p','WorkingDirectory','--value')==str(src)
    assert str(old) in nginx.read_text()
    assert json.loads((new/'frontend/dist/runr-release.json').read_text())['commit']==sha
    for f,b in overlay(src,old).items():
        assert ((new if f.startswith('frontend/') else dest)/f).read_bytes()==b
    replace(dest/'astra-patch.env',f'RUNR_RELEASE_COMMIT={sha}\nRENDER_GIT_COMMIT={sha}\n')
    replace(conf,f'[Service]\nWorkingDirectory={dest}\nEnvironmentFile={dest}/astra-patch.env\nExecStart=\nExecStart={dest}/deploy/start.sh api\n')
    try:
        reload_api(dest)
        switch(old,new)
    except BaseException:
        if str(new) in nginx.read_text():switch(new,old)
        conf.unlink()
        reload_api(src)
        raise

def detail_release():
    name='frontend/src/components/personalized/JobsWorkspace.jsx'
    sources['web']='astra-web-478b8be97009'
    old=base/sources['web']
    new=paths['web']
    assert digest(old/name)=='16daf165ff8c0fd25ddaeec1f2dd21c9ecc58419089a2234fa376cff37cdb60e'
    body=(old/name).read_text()
    for before,after in [('  const available = hasRunrDescription(job);', '  const available = hasRunrDescription(job);\n  const employerText = detailsLoaded && !detailError\n    ? String(job.originalPosting?.description_text || job.originalPosting?.description || job.description || "").trim()\n    : "";'), ('    </> : <section className="jobs-reading__section jobs-reading__pending"', '    </> : employerText ? <section className="jobs-reading__section" id="job-overview">\n      <h2>Employer description</h2>\n      <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{employerText}</p>\n    </section> : <section className="jobs-reading__section jobs-reading__pending"')]:
        assert body.count(before)==1
        body=body.replace(before,after)
    if action=='detail-stage':
        stage('web',{name:body.encode()})
        return
    assert (new/name).read_text()==body
    assert json.loads((new/'frontend/dist/runr-release.json').read_text())['commit']==sha
    assert any('Employer description' in f.read_text() and 'Browse all jobs' in f.read_text()
               for f in (new/'frontend/dist/assets').glob('*.js'))
    if action=='detail-rollback':
        old,new=new,old
    else:
        assert action=='detail-activate'
    text=nginx.read_text()
    assert str(old) in text and str(new) not in text
    replace(nginx,text.replace(str(old),str(new)))
    try:
        run('nginx','-t')
        run('systemctl','reload','nginx')
    except BaseException:
        replace(nginx,text)
        run('systemctl','reload','nginx')
        raise


if action.startswith('detail-'):detail_release()
elif action.startswith('browse-'):browse_release()
elif action=='stage':
    for role in sources:stage(role)
elif action=='check':migrate('check')
elif action=='activate':activate()
elif action=='rollback':rollback()
else:raise SystemExit('unknown action')
