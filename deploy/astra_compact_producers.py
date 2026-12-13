import fcntl,subprocess,sqlite3,shutil,os,pwd,json
from pathlib import Path
subprocess.run(['/opt/runr/.venv/bin/python','-B','/opt/runr-ops/astra_producer_recovery.py'],check=True)
guard=Path('/var/lib/runr/storage-policy/backups/backup.lock').open('rb')
fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
account=pwd.getpwnam('runr-acquisition')
os.setgroups([]);os.setgid(account.pw_gid);os.setuid(account.pw_uid)
base=Path('/srv/runr/state')
locks=[]
for name in ('publisher','linkedin','employer'):
 stream=(base/'locks'/(name+'.lock')).open('rb')
 fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
 locks.append(stream)
for role in ['linkedin','employer']:
 p=(base/'active'/role/('master_'+role+'_jobs_state.db')).resolve(strict=True)
 assert p.is_relative_to(base/'versions') and p.owner()=='runr-acquisition'
 before=p.stat().st_size
 assert shutil.disk_usage(p).free>before*2+(10<<30)
 db=sqlite3.connect(p.as_uri()+'?mode=rw',uri=True)
 def verify():
  assert db.execute('pragma quick_check').fetchall()==[('ok',)]
  assert db.execute('pragma foreign_key_check').fetchone() is None
  return db.execute('select count(*) from jobs').fetchone()[0]
 jobs=verify()
 assert jobs=={'linkedin':0,'employer':2}[role]
 db.execute('VACUUM')
 db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
 assert verify()==jobs
 db.close()
 print(role,before,p.stat().st_size,jobs,flush=True)
