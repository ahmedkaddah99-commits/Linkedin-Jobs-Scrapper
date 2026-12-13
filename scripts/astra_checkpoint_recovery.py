"""Off-host readback for superseded acquisition checkpoints, once per digest."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

root=Path.home()/'Runr Backups/astra/legacy'
root.mkdir(parents=True,exist_ok=True)
prefix='/srv/runr/backups/'
def ssh(cmd):
    return subprocess.check_output(['ssh','-o','ServerAliveInterval=20','runr-vps',cmd])
proof={}
for name in ssh('sudo find /srv/runr/backups/linkedin /srv/runr/backups/employer -name checkpoint.json').decode().splitlines():
    assert re.fullmatch(prefix+r'(linkedin|employer)/\1-202611\d{2}T\d+Z-[a-f0-9]+/checkpoint.json',name)
    manifest=json.loads(ssh('sudo cat '+name))
    db=manifest['backup']
    assert db['filename']=='master_'+manifest['role']+'_jobs_state.db'
    key=db['sha256']
    assert re.fullmatch('[a-f0-9]{64}',key)
    if key in proof:continue
    compressed=root/(key+'.gz')
    if not compressed.exists():
        pending=compressed.with_suffix('.pending')
        with pending.open('wb') as f:
            subprocess.run(['ssh','-o','ServerAliveInterval=20','runr-vps','sudo gzip -1c '+name[:-15]+db['filename']],stdout=f,check=True)
        pending.replace(compressed)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        dest=Path(tmp)/'check.sqlite3'
        digest=hashlib.sha256()
        with gzip.open(compressed) as source,dest.open('wb') as out:
            while block:=source.read(1<<20):
                digest.update(block)
                out.write(block)
                assert out.tell()<=512<<20
        assert digest.hexdigest()==key and dest.stat().st_size==db['bytes']
        con=sqlite3.connect(dest.as_uri()+'?mode=ro',uri=True)
        try:
            assert con.execute('pragma integrity_check').fetchall()==[('ok',)]
        finally:con.close()
    proof[key]={'verified':time.time(),'role':manifest['role'],'bytes':db['bytes']}
    print(manifest['role'],key[:10],len(proof),flush=True)
(root/'readback.json').write_text(json.dumps(proof))
