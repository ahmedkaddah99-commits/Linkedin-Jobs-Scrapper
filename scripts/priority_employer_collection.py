"""Persist successful employer sources and collect only the verified priority list."""
from __future__ import annotations
import argparse,csv,json,sqlite3,sys,hashlib,time,subprocess,re,shutil
from pathlib import Path
from datetime import datetime,timedelta,timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import workbook_employer_dry_run as m
from backend.acquisition.employer_rounds import stage_import, drain_import, MAX_DELIVERY_BYTES
from backend.acquisition.employer_focus import SCOPE_VERSION,review_title_candidate
from scripts.repair_focus_application_links import recover_link
from backend.acquisition.employer_rounds import next_batch, finish_member, summary
from backend.acquisition.catalog_storage_policy import finish_collection_batch

def connect(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path);db.row_factory=sqlite3.Row
    db.execute('''CREATE TABLE IF NOT EXISTS priority_employers(source_key TEXT PRIMARY KEY,
        rank TEXT NOT NULL,company_name TEXT NOT NULL,career_url TEXT NOT NULL,
        successful_method TEXT NOT NULL DEFAULT '',usable_jobs INTEGER NOT NULL DEFAULT 0,
        coverage TEXT NOT NULL DEFAULT 'partial',last_success_at TEXT NOT NULL DEFAULT '',
        last_attempt_at TEXT NOT NULL DEFAULT '',next_due_at TEXT NOT NULL DEFAULT '',
        failures INTEGER NOT NULL DEFAULT 0,enabled INTEGER NOT NULL DEFAULT 1,
        evidence_file TEXT NOT NULL DEFAULT '',coverage_limitations TEXT NOT NULL DEFAULT '')''')
    if 'coverage_limitations' not in {r[1] for r in db.execute('PRAGMA table_info(priority_employers)')}:
        db.execute("ALTER TABLE priority_employers ADD COLUMN coverage_limitations TEXT NOT NULL DEFAULT ''")
    if 'source_json' not in {r[1] for r in db.execute('PRAGMA table_info(priority_employers)')}:
        db.execute("ALTER TABLE priority_employers ADD COLUMN source_json TEXT NOT NULL DEFAULT '{}'")
    db.commit();return db

def record_success(db,row,*,jobs,method,coverage,evidence,at,limitations=''):
    if jobs<1:return
    key=hashlib.sha256((row['rank']+'|'+row['career_url']).encode()).hexdigest()
    due=at
    db.execute('''INSERT INTO priority_employers(source_key,rank,company_name,career_url,
        successful_method,usable_jobs,coverage,last_success_at,last_attempt_at,next_due_at,failures,evidence_file,coverage_limitations,source_json)
        VALUES(?,?,?,?,?,?,?,?,?,?,0,?,?,?) ON CONFLICT(source_key) DO UPDATE SET
        successful_method=excluded.successful_method,usable_jobs=excluded.usable_jobs,
        coverage=excluded.coverage,last_success_at=excluded.last_success_at,
        last_attempt_at=excluded.last_attempt_at,next_due_at=excluded.next_due_at,
        failures=0,evidence_file=excluded.evidence_file,coverage_limitations=excluded.coverage_limitations,source_json=excluded.source_json''',
        (key,row['rank'],row['company_name'],row['career_url'],method,jobs,coverage,at,at,due,evidence,limitations,json.dumps(row)));db.commit()

def deliver_focus(db, round_id, source, jobs, usable, outcome, started, deliver):
    """Keep a single durable slot. Acknowledge each chunk before staging the next."""
    payload = bytearray()
    accepted = 0
    limited = len(jobs) > 10000
    for job in jobs[:10000]:
        line = json.dumps(job, ensure_ascii=False).encode() + b'\n'
        if len(line) > MAX_DELIVERY_BYTES:
            limited = True
            continue
        if len(payload) + len(line) > MAX_DELIVERY_BYTES:
            stage_import(db, round_id, source, payload, usable=usable, focused=accepted,
                         outcome='_more_chunks', duration=time.monotonic()-started)
            drain_import(db, deliver)
            payload.clear()
        payload.extend(line)
        accepted += 1
    if limited:
        outcome = 'delivery_limit'
        with db:
            db.execute('''UPDATE priority_employers SET coverage='delivery_limit'
                WHERE source_key=? AND EXISTS (SELECT 1 FROM employer_collection_round_members m
                    WHERE m.round_id=? AND m.source_key=priority_employers.source_key AND m.claim=? AND m.state='running')''',
                (source['source_key'], round_id, source['claim']))
        print(json.dumps(dict(event=outcome, skipped=len(jobs)-accepted)), flush=True)
    if payload:
        stage_import(db, round_id, source, payload, usable=usable, focused=accepted,
                     outcome=outcome, duration=time.monotonic()-started)
        drain_import(db, deliver)
    else:
        finish_member(db, round_id, source['source_key'], claim=source['claim'], usable=usable,
                      outcome=outcome, seconds=time.monotonic()-started, failed=True)
    return outcome


def prepare_source(source,inventory):
    row={**inventory.get(source['rank'],{}),**json.loads(source.get('source_json') or '{}'),
         'rank':source['rank'],'company_name':source['company_name'],'career_url':source['career_url']}
    # Some verified boards need more than 100 requests for listing pagination
    # plus eligible job details. Keep overrides bounded and preserve title gating.
    row['_max_pages']=max(1,min(200,int(row.get('_max_pages',100))))
    row['_business_candidates_only']=True
    return row

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('stage',choices=['seed','observe','run','status'])
    p.add_argument('--registry',type=Path,required=True);p.add_argument('--seed',type=Path)
    p.add_argument('--inventory',type=Path);p.add_argument('--receipt',type=Path)
    p.add_argument('--output',type=Path);p.add_argument('--db',type=Path)
    p.add_argument('--export',type=Path,help='Export the current verified employer registry as CSV')
    p.add_argument('--retain-response-cache',action='store_true',help='Retain transient response bodies for a diagnostic round')
    p.add_argument('--limit',type=int,default=5);a=p.parse_args()
    db=connect(a.registry)
    if a.stage=='seed':
        rows=list(csv.DictReader(a.seed.open(encoding='utf-8-sig')))
        for row in rows:
            count=int(row.get('source_jobs_reported') or 0)
            if count<1:count=int(row.get('current_export_rows_attributed') or 0)
            if not count:continue
            key=hashlib.sha256((row['rank']+'|'+row['career_url']).encode()).hexdigest()
            db.execute('''INSERT OR IGNORE INTO priority_employers(source_key,rank,company_name,career_url,
                usable_jobs,successful_method,coverage,evidence_file,coverage_limitations) VALUES(?,?,?,?,?,?,?,?,?)''',
                (key,row['rank'],row['company_name'],row['career_url'],count,row.get('retry_methods') or row.get('source_platform',''),row.get('status','partial'),str(a.seed),row.get('limitation','')))
        db.commit()
    elif a.stage=='observe':
        receipt=json.loads(a.receipt.read_text(encoding='utf-8'));row=receipt['source']
        valid=[j for j in receipt.get('jobs',[]) if m.canonical(j.get('job_detail_url')) and len(m.plain(j.get('description','')))>=80]
        record_success(db,row,jobs=len(valid),method=receipt['method'],coverage=receipt.get('coverage','partial'),evidence=str(a.receipt),at=m.now(),limitations=receipt.get('coverage_limitations',''))
    elif a.stage=='run':
        if not a.inventory or not a.output or not a.db:p.error('run needs inventory, output and db')
        from uuid import uuid4
        a.output = a.output / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8])
        a.output.mkdir(parents=True,exist_ok=True)
        def deliver(payload, observed):
            subprocess.run([sys.executable,str(ROOT/'scripts/import_employer_focus.py'),
                '--input','-','--observed-at',observed,'--db',str(a.db)],
                input=payload,check=True,timeout=600)
        drain_import(db, deliver)
        round_id,chosen=next_batch(db,a.limit)
        print(json.dumps({'event':'round_batch_started','round_id':round_id,'employers':len(chosen)}),flush=True)
        inventory={r['rank']:r for r in csv.DictReader(a.inventory.open(encoding='utf-8-sig'))}
        t=m.Transport(a.output,webshare=True,max_attempts=500,seconds=600)
        started = time.monotonic()
        # Fetch independent employers concurrently; catalog imports remain serial.
        executor=ThreadPoolExecutor(max_workers=3)
        prepared={source['source_key']:prepare_source(source,inventory) for source in chosen}
        ready={}
        lag=[]
        def completed(future):
            ready[future]=time.monotonic()
        futures={key:executor.submit(m.collect,row,t,a.output,probe=False,browser=False,exclude_blue_collar=True)
                 for key,row in prepared.items()}
        for future in futures.values():
            future.add_done_callback(completed)
        batch_failed = False
        by_future={futures[source['source_key']]:source for source in chosen}
        for future in as_completed(by_future):
            lag.append(max(0,time.monotonic()-ready.get(future,time.monotonic())))
            source=by_future[future]
            source_start=started
            row=prepared[source['source_key']]
            try:
                result,jobs=future.result()
            except Exception as exc:
                batch_failed = True
                finish_member(db,round_id,source['source_key'],claim=source['claim'],outcome=type(exc).__name__,seconds=time.monotonic()-source_start,failed=True)
                continue
            usable=[j for j in jobs if m.canonical(j.get('job_detail_url')) and len(m.plain(j.get('description','')))>=80]
            # Previously admitted vacancies can be hidden even without a new description.
            withdrawn=[j for j in jobs if 'is_listed' in j and j['is_listed'] is not True
                       and m.canonical(j.get('job_detail_url')) and len(m.plain(j.get('description','')))<80]
            if not usable and result['status'] not in ('confirmed_complete','complete','partial','success','no_jobs','complete_zero_confirmed'):
                batch_failed = True
            at=m.now()
            if usable:
                record_success(db,row,jobs=len(usable),method=result.get('method',''),coverage=result['status'],evidence=str(a.output/'companies'/(row['rank']+'.json')),at=at,
                    limitations='Business-title details only; Germany enrichment only; max 100 pages and 500 round requests; absence closure disabled.')
            else:
                due=m.now()
                db.execute('UPDATE priority_employers SET last_attempt_at=?,next_due_at=?,failures=failures+1 WHERE source_key=?',(at,due,source['source_key']));db.commit()
            focused=[]
            for job in usable+withdrawn:
                country=str(job.get('country') or '').strip().casefold();loc=str(job.get('location') or '')
                germany=country in {'de','deu','germany','deutschland'} or (not country and re.search(r'\b(?:Germany|Deutschland)\b|(?:^|[,; ])DE(?:$|[,; ])',loc))
                if not germany or not review_title_candidate(job['title']):continue
                pages=() if 'is_listed' in job and job['is_listed'] is not True else (
                    job.get('source_page'),job['job_detail_url'],job['job_detail_url'].rstrip('/')+'/')
                for page in dict.fromkeys(pages):
                    candidate=recover_link({**job,'employer_focus':{'live_check':{'source_url':page}}},t.cache)
                    if candidate:
                        job={**job,'application_url':candidate['url'],'apply_url':candidate['url'],
                             'application_link_repair':{'source_url':page,'candidate':candidate}}
                        break
                raw_bytes=(a.output/job['raw_record_file']).read_bytes() if job.get('raw_record_file') else b'{}'
                raw=json.loads(raw_bytes)
                focused.append({**job,'country':'DE','url':job['job_detail_url'],'source_ats':job.get('source_platform') or 'career_site',
                    'source_raw_payload':raw,'source_company_name':job.get('legal_employer') or job['company_name'],
                    'employer_focus':{'scope_version':SCOPE_VERSION,'registry_rank':job['rank'],'raw_record_sha256':hashlib.sha256(raw_bytes).hexdigest(),'experience_decision':'deferred_to_validated_enrichment'}})
            if focused:
                outcome=deliver_focus(db,round_id,source,focused,len(usable),result['status'],source_start,deliver)
                if outcome=='delivery_limit':
                    batch_failed=True
                    result['status']=outcome
            else:
                finish_member(db,round_id,source['source_key'],claim=source['claim'],usable=len(usable),focused=len(focused),outcome=result['status'],seconds=time.monotonic()-source_start,failed=result['status'] not in ('confirmed_complete','complete','partial','success','no_jobs','complete_zero_confirmed') and not usable)
            if result.get('method')=='workday_cxs' and 'next_offset' in result and result['status']!='delivery_limit':
                # Persist only after the fenced settlement and all durable imports.
                # A crash before this write just repeats the same source pages.
                with db:
                    db.execute('''UPDATE priority_employers
                        SET source_json=json_set(source_json,'$._workday_offset',?)
                        WHERE source_key=? AND EXISTS (SELECT 1 FROM employer_collection_round_members m
                        WHERE m.round_id=? AND m.source_key=priority_employers.source_key AND m.claim=?
                        AND m.state IN ('completed','failed'))''',
                        (result['next_offset'],source['source_key'],round_id,source['claim']))
            print(json.dumps({'round_id':round_id,'rank':row['rank'],'usable_source_jobs':len(usable),'focus_candidates':len(focused),'status':result['status']}),flush=True)
        executor.shutdown(wait=True)
        transport=dict(
            requests=len(t.logs),retries=sum(1 for entry in t.logs if entry['retry']),
            throttles=sum(entry['status']==429 for entry in t.logs),
            response_bytes=sum(entry['bytes'] for entry in t.logs),
            failures=sum(entry['status']==0 for entry in t.logs),
            proxy=t.client.pool.summary(),ready_lag=max(lag,default=0),
            seconds=time.monotonic()-started,attempted=len(futures))
        m.atomic_json(a.registry.parent/'priority-transport.json',transport)
        print(json.dumps(dict(event='batch_transport',round_id=round_id,**transport)),flush=True)
        # First-round proof stays intact. Later rounds retain job records and
        # durable imported originals, without accumulating every HTTP body.
        if round_id and round_id>1 and not a.retain_response_cache:
            cache=t.cache.resolve()
            assert cache.is_relative_to(a.output.resolve()) and cache.name=='cache'
            try:shutil.rmtree(cache)
            except OSError as exc:print(json.dumps({'event':'response_cache_cleanup_failed','error':type(exc).__name__}),flush=True)
        print(json.dumps({'event':'round_progress',**summary(db)}),flush=True)
        if not a.retain_response_cache:
            finish_collection_batch(a.output, failed=batch_failed)
    if a.export:
        columns=('rank','company_name','career_url','successful_method','last_success_at','usable_jobs','coverage','coverage_limitations')
        m.write_csv(a.export,[{k:r[k] for k in columns} for r in db.execute('SELECT * FROM priority_employers WHERE enabled=1 ORDER BY CAST(rank AS INTEGER)')])
    print(json.dumps({'priority_employers':db.execute('SELECT count(*) FROM priority_employers WHERE enabled=1').fetchone()[0],**summary(db)}),flush=True)

if __name__=='__main__':main()
