"""Join a native catalog restore to the independently verified evidence pack."""
import argparse
import json
import sqlite3
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.astra_evidence_backup import HEADER,MAX
from backend.acquisition.catalog_storage_policy import referenced_evidence
from backend.acquisition.storage_evidence import restore_catalog_evidence
from scripts.maintain_storage_policy import verify_history


def inventory(path,folder):
    verify_history(path)
    db=sqlite3.connect(path.resolve(strict=True).as_uri()+'?mode=ro',uri=True)
    refs=referenced_evidence(db)
    print('distinct referenced evidence',len(refs),flush=True)
    samples={}
    for table in ('job_source_observations','job_posting_versions'):
        for order in ('asc','desc'):
            for raw, in db.execute(f"""select payload_json from {table}
                where instr(payload_json,'storage_evidence_key')>0 order by rowid {order} limit 12"""):
                data=json.loads(raw)
                if data.get('storage_evidence_key'):samples[data['storage_evidence_key']]=data
    db.close()
    if not refs or not samples:raise ValueError('no evidence sample')
    end=time.monotonic()+3600
    while not (folder/'evidence.json').exists():
        if time.monotonic()>end:raise RuntimeError('waiting for verified pack')
        time.sleep(5)
    proof=json.loads((folder/'evidence.json').read_text())
    if not proof['full_offhost_readback_verified']:raise ValueError('missing readback')
    n=len(refs)
    recovered=0
    with (folder/'evidence.pack').open('rb',buffering=4<<20) as inp:
        sha,count=HEADER.unpack(inp.read(HEADER.size))
        if sha.hex()!=proof['inventory_sha256'] or count!=proof['objects']:raise ValueError('unexpected generation')
        for _ in range(count):
            key,size=HEADER.unpack(inp.read(HEADER.size))
            if not 0<size<=MAX:raise ValueError('invalid frame')
            name='private/catalog/evidence/'+key.hex()+'.json.gz'
            refs.discard(name)
            body=inp.read(size)
            if name in samples:
                envelope=restore_catalog_evidence(samples.pop(name),{name:body})
                if envelope['schema_version']!=1:raise ValueError('unexpected catalog format')
                recovered+=1
    from scripts.astra_evidence_backup import verify
    supplemental=0
    for path in (folder/'recovered').glob('*'):
        if not path.is_file() or path.stat().st_size>MAX:raise ValueError('invalid recovery frame')
        blob=path.read_bytes()
        if verify(blob).hex()!=path.name:raise ValueError('supplemental digest mismatch')
        name='private/catalog/evidence/'+path.name+'.json.gz'
        if name in samples:
            restore_catalog_evidence(samples.pop(name),{name:blob})
            recovered+=1
        if name in refs:
            refs.remove(name)
            supplemental+=1
    receipt=dict(referenced=n,missing=len(refs),objects=count,hydrated=recovered,supplemental=supplemental,
                 inventory_sha256=sha.hex(),checked_at=time.time())
    print(json.dumps(receipt))
    (folder/'restore-join.json').write_text(json.dumps(receipt))
    if refs or samples:raise ValueError('unresolved evidence references')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('db',type=Path)
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    inventory(args.db,args.folder)
