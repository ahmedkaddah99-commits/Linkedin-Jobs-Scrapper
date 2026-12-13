"""Bounded import through the existing catalog repository, without absence closure."""
from __future__ import annotations
import argparse,json,sys,hashlib,collections,os
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.repositories.sqlite_acquisition import SqliteAcquisitionStore
from backend.acquisition.employer_focus import scope_reason,SCOPE_VERSION
from backend.acquisition.quality import canonicalize_url

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True);p.add_argument('--db',type=Path,required=True)
    p.add_argument('--limit',type=int,default=10000);p.add_argument('--dry-run',action='store_true')
    p.add_argument('--observed-at')
    a=p.parse_args()
    data=sys.stdin.buffer.read() if str(a.input)=='-' else a.input.read_bytes()
    rows=[json.loads(line) for line in data.splitlines() if line]
    if len(rows)>a.limit:
        raise ValueError('focus_batch_would_truncate')
    rows=[r for r in rows if not scope_reason(r)]
    groups=collections.defaultdict(list)
    for r in rows:
        legal=r.get('legal_employer') or r['company_name']
        groups[(r['rank'],legal)].append(r)
    if a.dry_run:print(json.dumps({'candidates':len(rows),'legal_employer_groups':len(groups)}));return
    store=SqliteAcquisitionStore(a.db,initialize=False)
    stamp=a.observed_at or datetime.now(timezone.utc).isoformat()
    digest=hashlib.sha256((a.observed_at or "").encode()+data).hexdigest()
    with store._connect() as conn:
        committed=conn.execute('SELECT 1 FROM acquisition_cycles WHERE window_key=? AND status=? AND error_code=?',
            ('employer-focus-'+digest+'-'+str(a.limit),'degraded','focus_import_staged_for_enrichment')).fetchone()
        if committed:
            print(json.dumps({'status':'already_imported'}));return
    cycle=store.claim_due_cycle(window_key='employer-focus-'+digest+'-'+str(a.limit),lease_owner='employer-focus',scheduled_at=stamp,lease_seconds=3600,force=True,scope_key='employer-focus-'+digest+'-'+str(a.limit))
    recovering=cycle is None
    if recovering:
        with store._connect() as conn:
            previous=conn.execute('SELECT * FROM acquisition_cycles WHERE window_key=?',('employer-focus-'+digest+'-'+str(a.limit),)).fetchone()
        if previous and previous['status']=='running' and previous['lease_owner']=='employer-focus':
            # The enclosing collector/import service holds its exclusive flock;
            # replay of this same source inventory is idempotent by observation.
            cycle=dict(previous)
        elif previous and previous['status']=='degraded' and previous['error_code']=='focus_import_staged_for_enrichment':
            print(json.dumps({'status':'already_imported'}));return
        else:
            raise RuntimeError('focus_import_not_committed')
    cycle_id=cycle['cycle_id'];targets=[]
    for (rank,legal),jobs in groups.items():
        target_id='verified_employer_'+hashlib.sha256((rank+'|'+legal).encode()).hexdigest()[:24]
        first=jobs[0]
        targets.append({'target_id':target_id,'target_kind':'employer_career_site','display_name':legal,
            'canonical_company_name':legal,'canonical_target_url':canonicalize_url(first['career_url']),
            'provenance_url':canonicalize_url(first['company_website']),'request_url':canonicalize_url(first['career_url']),
            'connector':'producer_employer_site','provider':first.get('source_platform') or 'career_site',
            'enabled':True,'publication_enabled':True,'config':{'canonical_company_name':legal,'employer_focus':{'scope_version':SCOPE_VERSION,'registry_rank':rank},'absence_grace_attempts':3}})
    store.ensure_targets(targets);store.ensure_cycle_tasks(cycle_id,targets)
    task_ids=store.list_cycle_task_ids(cycle_id)
    for target,((rank,legal),jobs) in zip(targets,groups.items()):
        counts=collections.Counter()
        for start in range(0,len(jobs),20):
            result=store.ingest_snapshots_bulk([{'cycle_id':cycle_id,'task_id':task_ids[target['target_id']],
                'target_id':target['target_id'],'observed_at':stamp,'complete_snapshot':False,
                'valid_snapshot':True,'closure_safe':False,'jobs':jobs[start:start+20]}])
            summary=result['targets'][target['target_id']]
            counts.update({field:summary[field] for field in
                           ('observed','new','updated','unchanged','closed','rejected','duplicates')})
            print(json.dumps({'event':'focus_import_batch','rank':rank,'jobs':len(jobs[start:start+20]),'result':result},default=str),flush=True)
        task_id=task_ids[target['target_id']]
        if recovering:
            # Previously committed chunks replay as no-ops. Count their durable
            # presence once without claiming their original changes as new.
            with store._connect() as conn:
                counts['observed']=conn.execute(
                    'SELECT count(*) FROM job_source_cycle_observations WHERE cycle_id=? AND task_id=?',
                    (cycle_id,task_id)).fetchone()[0]
        store.complete_task(task_id,status='partial',
            result=dict(counts,valid_snapshot=True,complete_snapshot=False,closure_safe=False),
            error_code='filtered_scope_not_complete_employer_snapshot')
    def queue(conn):
        conn.execute("""INSERT OR IGNORE INTO job_enrichment_queue(version_id,canonical_job_id,content_hash,state,updated_at)
            SELECT v.version_id,j.canonical_job_id,v.content_hash,'pending',?
            FROM canonical_jobs j JOIN job_posting_versions v ON v.version_id=j.current_version_id
            WHERE json_valid(v.payload_json) AND json_extract(v.payload_json,'$.employer_focus.scope_version')=?
              AND COALESCE(json_extract(v.payload_json,'$.listing_visibility'),'') NOT IN ('hidden','unverified')
              AND j.lifecycle_state='active'""",(stamp,SCOPE_VERSION))
    store._run_transaction(queue)
    store.complete_cycle(cycle_id,status='degraded',lease_owner='employer-focus',lease_token=cycle['lease_token'],error_code='focus_import_staged_for_enrichment')
    print(json.dumps({'status':'staged_for_enrichment','input_jobs':len(rows),'groups':len(groups),'cycle_id':cycle_id}),flush=True)

if __name__=='__main__':
    from backend.acquisition.catalog_storage_policy import catalog_lock
    # Claim, staged writes, queue insert and completion must all share the
    # maintenance fence, including recovery of an interrupted claim.
    with catalog_lock():
        main()
