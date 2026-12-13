"""One-time, pre-lifecycle Alloy migration. Disable the old overview timer first."""
import sys
apply=sys.argv[1:]==['--apply']
from pathlib import Path
import time,subprocess,os,shutil
p=Path('/etc/alloy/config.alloy')
s=p.read_text()
a=s.index('loki.source.file "runr_acquisition_health"')
b=s.index('// END RUNR ACQUISITION OBSERVABILITY',a)
assert s[a:b].count('loki.source.file')==1 and 'health-events.jsonl' in s[a:b]
assert 'runr_e2e' in s[b:]
base=Path('/var/lib/runr/observability')
names='acquisition.prom health-events.jsonl health-events.jsonl.1 pipeline.json pipeline.prom health.json catalog.json catalog.before-sqlite.json e2e-events.previous.jsonl'.split()
paths=[base/name for name in names]
assert all(x.is_file() and not x.is_symlink() and x.stat().st_mtime<time.time()-7*86400 for x in paths)
assert all(time.time()-(base/name).stat().st_mtime<300 for name in ['e2e.prom','customer.prom'])
print(len(paths),sum(x.stat().st_blocks*512 for x in paths),flush=True)
candidate=p.with_name('astra-check.alloy')
candidate.write_text(s[:a]+s[b:])
candidate.chmod(0o600)
r=subprocess.run(['alloy','validate',str(candidate)],capture_output=True)
print('validation',r.returncode)
if r.returncode:raise RuntimeError('alloy validate failed')
if apply:
 rollback=p.with_name('config.pre-astra')
 assert not rollback.exists()
 shutil.copy2(p,rollback)
 rollback.chmod(0o600)
 shutil.copystat(p,candidate)
 candidate.replace(p)
 try:
  subprocess.run(['systemctl','reload','alloy'],check=True)
  subprocess.run(['systemctl','is-active','alloy'],check=True)
 except BaseException:
  shutil.copy2(rollback,p)
  subprocess.run(['systemctl','reload','alloy'])
  raise
 for x in paths:x.unlink()
else:candidate.unlink()
