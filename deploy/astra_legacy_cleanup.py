"""Retire pre-cutover Runr snapshots after verified per-digest recovery."""
from pathlib import Path
import json, time, sys, hashlib, shutil, fcntl, subprocess

root=Path('/var/lib/runr/storage-policy')
legacy=Path('/var/lib/runr/customer-backups')
proof=json.loads((root/'legacy-readback.json').read_text())
assert len(proof)==6 and all(0<=time.time()-v['verified']<86400 for v in proof.values())
for role in ['app','employer','linkedin']:
    folders=sorted((root/'backups'/role).glob('20*'))
    assert len(folders)==2
    for folder in folders:
        verification=json.loads((folder/'offhost-verified.json').read_text())
        assert verification['full_offhost_readback_verified'] and verification['sqlite_snapshot_consistent']
    assert 0<time.time()-verification['created_at']<86400
for unit in ['runr-acquisition-backup.service','runr-acquisition-backup.timer']:
    assert subprocess.check_output(['systemctl','show',unit,'-p','ActiveState','--value']).strip() in (b'inactive',b'failed')
assert b'/opt/runr-ops/storage_backup.py create' in subprocess.check_output(['systemctl','show','runr-customer-backup.service','-p','ExecStart'])
handles=[]
for lock in [legacy/'backup.lock',root/'backups/backup.lock']:
    handle=lock.open('rb')
    fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    handles.append(handle)
old=[]
for role in ('linkedin','employer'):
    for folder in (Path('/srv/runr/backups')/role).iterdir():
        assert not folder.is_symlink() and folder.name.startswith(role+'-202611')
        checkpoint=json.loads((folder/'checkpoint.json').read_text())
        assert checkpoint['role']==role and checkpoint['checkpoint_id']==folder.name
        name='master_'+role+'_jobs_state.db'
        assert all(p.is_file() and not p.is_symlink() and p.name in {
            'checkpoint.json','.runr-checkpoint','off-host-receipt.json',name} for p in folder.iterdir())
        with (folder/name).open('rb') as stream:
            key=hashlib.file_digest(stream,'sha256').hexdigest()
        assert checkpoint['backup']['sha256']==key and proof[key]['role']==role
        old.append(folder)
assert len(old)==22
leftovers=[legacy/'snapshot.sqlite3',legacy/'snapshot.sqlite3.gz']
assert all(p.is_file() and not p.is_symlink() and time.time()-p.stat().st_mtime>28*86400 for p in leftovers)
assert sum(p.stat().st_size for p in leftovers)==2393804662
manifest={'legacy_checkpoints':len(old),'failed_temporary_files':len(leftovers),
          'allocated_bytes':sum(p.stat().st_blocks*512 for p in old+leftovers+[f for d in old for f in d.iterdir()])}
print(json.dumps(manifest),flush=True)
if sys.argv[1:]==['--apply']:
    for folder in old:shutil.rmtree(folder)
    for p in leftovers:p.unlink()
    print('removed',len(old)+len(leftovers))
