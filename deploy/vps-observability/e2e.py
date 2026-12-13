"""Bounded read-only VPS pipeline snapshots and sanitized execution events."""
import json
import math
import os
import sqlite3
import subprocess
import time
from functools import lru_cache
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path('/var/lib/runr/observability')
DB = Path('/var/lib/runr/customer-candidate-db/backend.sqlite3')
PRIORITY_DB = Path('/srv/runr/state/priority-employers.sqlite3')
COMPONENTS = {
    'linkedin': 'runr-acquisition-linkedin', 'employer': 'runr-acquisition-employer',
    'publisher': 'runr-acquisition-publisher', 'backfill': 'runr-publish-recent-once-20261012',
    'publication': 'runr-catalog-publication', 'retention': 'runr-producer-retention',
    'lifecycle': 'runr-job-lifecycle', 'enrichment': 'runr-job-descriptions',
    'matching': 'runr-profile-job-facts', 'api': 'runr-api-candidate', 'worker': 'runr-worker-candidate',
    'availability': 'runr-job-availability', 'backup': 'runr-customer-backup',
    'files': 'runr-storage-policy-files', 'objects': 'runr-storage-policy-objects',
    'database': 'runr-storage-policy-database',
    'observer': 'runr-e2e-observer',
    'storage_maintenance': 'runr-catalog-storage-maintenance',
    'priority_employer': 'runr-priority-employer',
}


def point(name, value, **labels):
    return {'name': 'runr_e2e_' + name, 'value': value, 'labels': labels}


@lru_cache(maxsize=1)
def publication_reasons():
    import ast
    release=subprocess.check_output(['systemctl','show',COMPONENTS['publisher']+'.service',
                                     '-p','WorkingDirectory','--value'],text=True,timeout=5).strip()
    if not release:
        raise RuntimeError('publisher release missing')
    tree=ast.parse((Path(release)/'backend/acquisition/job_publication_completeness.py').read_text())
    allowed={n.value.value for n in tree.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant)
             and isinstance(n.value.value,str) and any(isinstance(t,ast.Name) and t.id.startswith('REASON_') for t in n.targets)}
    allowed.update(('owner_blue_collar_job','posted_over_30_days','first_seen_over_30_days','blue_collar_rules',
                    'owner_required_experience_over_two','owner_role_policy_excluded','owner_excluded_employer',
                    'employer_focus_contract_or_title_excluded','employer_focus_enrichment_pending',
                    'employer_focus_business_classification_unconfirmed','employer_focus_language_review_required',
                    'employer_focus_contract_excluded','employer_focus_required_experience_over_two'))
    return allowed


def reason_label(value):
    if isinstance(value,str) and value.startswith('{'):
        try:value=json.loads(value).get('code','other')
        except ValueError:return 'other'
    return value if isinstance(value,str) and value in publication_reasons() else 'other'


def connect(path):
    db = sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True, timeout=2)
    db.execute('PRAGMA cache_size=-2048')
    deadline = time.monotonic() + 20
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
    return db


def sources():
    result = []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
    for source, key in [('linkedin', 'linkedin_job_id'), ('employer', 'source_key')]:
        with connect(Path('/srv/runr/state/active') / source / ('master_' + source + '_jobs_state.db')) as db:
            counts = db.execute(f'''SELECT count(*),sum(date(i.retention_date)>=date(?)),
                sum(date(i.retention_date)<date(?)),sum(i.retention_date IS NULL)
                FROM jobs j LEFT JOIN runr_retention_index i ON i.source=? AND i.job_key=j.{key}''',
                (cutoff, cutoff, source)).fetchone()
            for stage, value in zip(('stored', 'recent_date', 'expired_date', 'unknown_date'), counts):
                result.append(point('source_jobs', value or 0, source=source, stage=stage))
            for reason, count in db.execute('SELECT reason,count(*) FROM runr_retired_jobs GROUP BY reason'):
                safe = reason if reason in ('retention_30_days', 'blue_collar_rules', 'posted_over_30_days', 'first_seen_over_30_days') else 'other'
                result.append(point('retired_jobs', count, source=source, reason=safe))
    return result


def eligibility():
    import ijson
    path=Path('/srv/runr/shared/inputs/manifest-generations/active/SOURCE_ELIGIBILITY_MANIFEST.json')
    with path.open('rb') as stream:counts=next(ijson.items(stream,'counts'))
    return [point('manifest_records',int(v),measure=k) for k,v in counts.items() if isinstance(v,(int,float))]


def catalog():
    result = []
    with connect(DB) as db:
        for state, count in db.execute('SELECT lifecycle_state,count(*) FROM canonical_jobs GROUP BY lifecycle_state'):
            result.append(point('catalog_jobs', count, state=state))
        head = db.execute('SELECT publication_id,updated_at FROM acquisition_publication_head WHERE head_id=1').fetchone()
        if head:
            result.append(point('published_jobs', db.execute('SELECT count(*) FROM acquisition_publication_jobs WHERE publication_id=?', (head[0],)).fetchone()[0]))
            result.append(point('head_timestamp_seconds', datetime.fromisoformat(head[1]).timestamp()))
        for source, rowid, complete, stamp in db.execute('SELECT source,source_rowid,bootstrap_complete,updated_at FROM acquisition_publisher_checkpoints'):
            source = 'employer' if source == 'employer_site' else source
            result.extend([point('checkpoint_rowid', rowid, source=source), point('bootstrap_complete', complete, source=source),
                           point('checkpoint_timestamp_seconds', datetime.fromisoformat(stamp).timestamp(), source=source)])
        for state, count in db.execute('SELECT status,count(*) FROM acquisition_publication_queue GROUP BY status'):
            result.append(point('publication_queue_jobs', count, state=state))
    return result


def enrichment():
    result = []
    with connect(DB) as db:
        head = db.execute('SELECT publication_id FROM acquisition_publication_head WHERE head_id=1').fetchone()[0]
        for state,count in db.execute('''SELECT CASE WHEN d.version_id IS NULL THEN 'source_only' ELSE 'summary_stored' END,count(*)
            FROM acquisition_publication_jobs a JOIN canonical_jobs j USING(canonical_job_id)
            JOIN job_posting_versions v ON v.version_id=j.current_version_id
            LEFT JOIN job_description_intelligence d ON d.version_id=v.version_id AND d.content_hash=v.content_hash
            WHERE a.publication_id=? GROUP BY 1''',(head,)):
            result.append(point('published_summary_coverage', count, state=state))
        for state, count in db.execute('''SELECT q.state,count(*) FROM job_enrichment_queue q
            JOIN canonical_jobs j ON j.current_version_id=q.version_id
            JOIN acquisition_publication_jobs a ON a.canonical_job_id=j.canonical_job_id
            WHERE a.publication_id=? GROUP BY q.state''', (head,)):
            result.append(point('enrichment_jobs', count, state=state))
        for error, count in db.execute('''SELECT q.error_code,count(*) FROM job_enrichment_queue q
            JOIN canonical_jobs j ON j.current_version_id=q.version_id
            JOIN acquisition_publication_jobs a ON a.canonical_job_id=j.canonical_job_id
            WHERE a.publication_id=? AND q.error_code<>'' GROUP BY q.error_code''', (head,)):
            safe = error if error in ('source_missing', 'source_incomplete', 'filter_validation_failed', 'description_has_no_supported_facts', 'description_output_not_english', 'daily_budget_exceeded', 'blue_collar_excluded') else 'other'
            result.append(point('enrichment_errors', count, reason=safe))
        for stage, count in db.execute('''SELECT 'function_indexed',count(DISTINCT j.canonical_job_id)
            FROM canonical_jobs j JOIN job_filter_roles r ON r.version_id=j.current_version_id
            JOIN job_posting_versions v ON v.version_id=j.current_version_id AND v.content_hash=r.content_hash
            JOIN acquisition_publication_jobs a ON a.canonical_job_id=j.canonical_job_id
            WHERE a.publication_id=?''', (head,)):
            result.append(point('coverage_jobs', count, stage=stage))
        for stage, table in [('description_stored', 'job_description_intelligence'), ('matching_facts', 'profile_job_facts')]:
            count = db.execute(f'''SELECT count(*) FROM canonical_jobs j JOIN {table} f ON f.version_id=j.current_version_id
                JOIN job_posting_versions v ON v.version_id=j.current_version_id AND v.content_hash=f.content_hash
                JOIN acquisition_publication_jobs a ON a.canonical_job_id=j.canonical_job_id
                WHERE a.publication_id=?''', (head,)).fetchone()[0]
            result.append(point('coverage_jobs', count, stage=stage))
    return result


def gate():
    with connect(DB) as db:
        # Count current queue reasons; history rows and reasons are not unique jobs.
        return [point('gate_reasons', count, reason=reason_label(reason))
            for reason, count in db.execute('''SELECT r.value,count(*) FROM acquisition_publication_queue q,
                json_each(q.reason_codes_json) r WHERE q.status='rejected' GROUP BY r.value''')]


def visibility():
    import sys
    release=subprocess.check_output(['systemctl','show',COMPONENTS['api']+'.service','-p','WorkingDirectory','--value'],text=True,timeout=5).strip()
    if not release or not Path(release).is_dir():raise RuntimeError('serving_release_unavailable')
    sys.path.insert(0, release)
    os.environ.update(DATABASE_BACKEND='sqlite', SQLITE_DATABASE_PATH=str(DB), RUNR_SKIP_PROJECT_DOTENV='1')
    from backend.repositories.sqlite_personalized_jobs import SqlitePersonalizedJobsStore
    result = SqlitePersonalizedJobsStore(DB, initialize=False).query_published_jobs('e2e-observer', limit=1)
    return [point('customer_query_jobs', result['total'])]


def collection():
    from collections import Counter
    result=[]
    with connect(Path('/srv/runr/state/active/linkedin/master_linkedin_jobs_state.db')) as db:
        run=db.execute('SELECT run_id,started_at,status FROM runs ORDER BY started_at DESC LIMIT 1').fetchone()
        attempts=db.execute('SELECT run_id,status FROM detail_attempts ORDER BY rowid DESC LIMIT 2000').fetchall()
        for state,count in Counter(status for runid,status in attempts if runid==run[0]).items():
            result.append(point('collection_latest',count,source='linkedin',measure='detail_attempts',state=state))
        result.append(point('collection_detail_window_truncated',int(bool(attempts) and len(attempts)==2000 and attempts[-1][0]==run[0]),source='linkedin'))
        for state,count in db.execute('SELECT status,count(*) FROM company_scans WHERE run_id=? GROUP BY status',(run[0],)):
            result.append(point('collection_latest',count,source='linkedin',measure='company_scans',state=state))
        result.append(point('collection_latest_timestamp_seconds',datetime.fromisoformat(run[1].replace('Z','+00:00')).timestamp(),source='linkedin'))
    with connect(Path('/srv/runr/state/active/employer/master_employer_jobs_state.db')) as db:
        for state,count in db.execute('SELECT status,count(*) FROM companies GROUP BY status'):
            result.append(point('employer_scan_inventory',count,state=state))
        for state,count in db.execute('SELECT classification,count(*) FROM coverage_receipts GROUP BY classification'):
            result.append(point('employer_coverage_inventory',count,state=state))
    return result


def repeated_outcomes(db):
    # Use the last two settled attempts per employer, excluding old or in-flight observations.
    counts=db.execute("""WITH recent AS (
        SELECT m.source_key,m.state,m.outcome,
            row_number() OVER (PARTITION BY m.source_key ORDER BY m.round_id DESC) AS rn
        FROM employer_collection_round_members m JOIN priority_employers p USING(source_key)
        WHERE p.enabled=1 AND m.state IN ('completed','failed') AND julianday(m.finished_at)>=julianday('now','-1 day')
        AND julianday(m.finished_at)<=julianday('now')
    ), pairs AS (
        SELECT source_key,sum(state='failed') AS failed,sum(outcome='partial') AS partial,
            sum(outcome='zero_unproven') AS empty
        FROM recent WHERE rn<=2 GROUP BY source_key HAVING count(*)=2
    ) SELECT count(*),sum(failed=2),sum(partial=2),sum(empty=2) FROM pairs""").fetchone()
    return [point('repeat_employers',value,measure=label)
            for label,value in zip(('paired','failed_twice','partial_twice','unproven_zero_twice'),counts)
            if value is not None]


def employer_rounds():
    with connect(PRIORITY_DB) as db:
        result=[point('priority_employers',db.execute('SELECT count(*) FROM priority_employers WHERE enabled=1').fetchone()[0])]
        result.append(point('employer_rounds_completed_total',db.execute('SELECT count(*)+(SELECT rounds_completed FROM employer_collection_totals WHERE id=1) FROM employer_collection_rounds WHERE finished_at IS NOT NULL').fetchone()[0]))
        current=db.execute('SELECT round_id,started_at,finished_at,employers_total FROM employer_collection_rounds ORDER BY round_id DESC LIMIT 1').fetchone()
        if current:
            round_id,start,end,total=current
            result.extend([point('employer_round_id',round_id),point('employer_round_employers_total',total),
              point('employer_round_elapsed_seconds',(datetime.fromisoformat(end).timestamp() if end else time.time())-datetime.fromisoformat(start).timestamp())])
            counts=dict(db.execute('SELECT state,count(*) FROM employer_collection_round_members WHERE round_id=? GROUP BY state',(round_id,)))
            result.extend(point('employer_round_employers',counts.get(state,0),state=state) for state in ('pending','running','delivering','completed','failed'))
            for measure,sql in [('with_jobs','sum(CASE WHEN usable_jobs>0 THEN 1 ELSE 0 END)'),('usable_job_observations','sum(usable_jobs)'),('focus_candidates','sum(focus_jobs)')]:
                count=db.execute(f'SELECT COALESCE({sql},0) FROM employer_collection_round_members WHERE round_id=?',(round_id,)).fetchone()[0]
                result.append(point('employer_round_yield',count,measure=measure))
        last=db.execute('SELECT started_at,finished_at FROM employer_collection_rounds WHERE finished_at IS NOT NULL ORDER BY round_id DESC LIMIT 1').fetchone()
        if last:result.append(point('employer_round_last_duration_seconds',datetime.fromisoformat(last[1]).timestamp()-datetime.fromisoformat(last[0]).timestamp()))
        result.extend(repeated_outcomes(db))
        for state,count in db.execute("SELECT outcome,count(*) FROM employer_collection_round_members WHERE round_id=(SELECT max(round_id) FROM employer_collection_rounds) AND state IN ('completed','failed') GROUP BY outcome"):
            # Bound exported labels to known states; exception names are folded into error.
            label=state if state in ('complete','partial','confirmed_complete','no_jobs','zero_unproven','complete_zero_confirmed','focus_import_failed','failed','blocked','delivery_limit') else 'other'
            result.append(point('employer_round_outcomes',count,state=label))
        return result


def availability():
    with connect(DB) as db:
        rows=dict(db.execute('''SELECT COALESCE(a.state,'unverified'),count(*) FROM (
          SELECT canonical_job_id FROM acquisition_publication_jobs
          WHERE publication_id=(SELECT publication_id FROM acquisition_publication_head WHERE head_id=1)
          UNION SELECT canonical_job_id FROM job_availability WHERE state='deleted' AND was_published=1
        ) visible LEFT JOIN job_availability a USING(canonical_job_id) GROUP BY COALESCE(a.state,'unverified')'''))
        return [point('job_availability_jobs',rows.get(state,0),state=state) for state in ('active','deleted','unverified')]


def storage():
    import shutil
    disk=shutil.disk_usage('/srv/runr')
    result=[point('disk_bytes',value,measure=label) for label,value in
            [('total',disk.total),('used',disk.used),('free',disk.free)]]
    for store,path in [('catalog',DB),*[(s,Path('/srv/runr/state/active')/s/('master_'+s+'_jobs_state.db')) for s in ('linkedin','employer')]]:
        result.append(point('database_file_bytes',path.stat().st_size,store=store))
        result.append(point('database_allocated_bytes',path.stat().st_blocks*512,store=store))
        wal=Path(str(path)+'-wal')
        result.append(point('database_wal_bytes',wal.stat().st_size if wal.exists() else 0,store=store))
        with connect(path) as db:
            free=db.execute('PRAGMA freelist_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0]
            result.append(point('database_reusable_bytes',free,store=store))
    for role in ('producer-retention','job-lifecycle'):
        p=Path('/srv/runr/exports/receipts')/(role+'-latest.json')
        if not p.exists():continue
        receipt=json.loads(p.read_text())
        result.append(point('cleanup_receipt_timestamp_seconds',p.stat().st_mtime,stage=role))
        for item in receipt if isinstance(receipt,list) else [receipt]:
            for field in ('scanned','removed','remaining_jobs','expired_jobs','physical_rows_deleted','pass_complete'):
                if field in item:result.append(point('cleanup_latest',int(item[field]),stage=role,source=item.get('source','catalog'),measure=field))
    return result


def provider():
    receipt=json.loads((PRIORITY_DB.parent/'enrichment-credit.json').read_text())
    if not 0<=time.time()-receipt['at']<1800:raise ValueError('stale credit status')
    if receipt['state'] not in ('payment_required','credit_check_failed','available'):
        raise ValueError('unknown credit status')
    return [point('enrichment_held',int(receipt['state']!='available'),reason=receipt['state'])]


def budget():
    day = datetime.now(timezone.utc).date().isoformat()
    with connect(Path('/srv/runr/state/nemo-enrichment-usage.sqlite3')) as db:
        rows = db.execute('SELECT state,count(*),sum(reserved),sum(cost) FROM calls WHERE day=? GROUP BY state', (day,)).fetchall()
        charged, uncertain = db.execute("""SELECT coalesce(sum(cost),0),
            coalesce(sum(CASE WHEN cost IS NULL THEN reserved ELSE 0 END),0)
            FROM calls WHERE day>=? AND day<?""",(day[:7]+'-01',day[:7]+'-32')).fetchone()
    result = [point('ai_month_dollars',charged,measure='recorded'),
              point('ai_month_dollars',uncertain,measure='uncertain_and_inflight')]
    for state, count, reserved, cost in rows:
        result.extend([point('ai_calls_today', count, state=state), point('ai_reserved_dollars_today', reserved or 0, state=state),
                       point('ai_recorded_cost_dollars_today', cost or 0, state=state)])
    # The limit is read from the installed service, not assumed from old docs.
    command = subprocess.check_output(['systemctl', 'show', 'runr-job-descriptions.service', '-p', 'ExecStart', '--value'], text=True)
    import re
    for flag, name in [('monthly-budget', 'monthly_dollars'), ('workers', 'workers'), ('max-jobs', 'jobs_per_run'), ('runtime-seconds', 'runtime_seconds')]:
        match = re.search(r'--' + flag + r'\s+(\d+(?:\.\d+)?)', command)
        if match:
            result.append(point('configured_limit', float(match[1]), component='enrichment', limit=name))
            if flag=='monthly-budget':
                result.append(point('ai_month_dollars', float(match[1]), measure='limit'))
                result.append(point('ai_month_dollars', float(match[1])-charged-uncertain, measure='remaining'))
        elif flag=='monthly-budget':
            raise ValueError('missing monthly cap')
    return result


def resources(previous):
    result, states = [], {}
    props = ['LoadState','ActiveState','Result','MemoryCurrent','MemoryPeak','MemoryMax','MemoryHigh','CPUUsageNSec','CPUQuotaPerSecUSec','TasksCurrent','TasksMax','ExecMainStatus']
    for component, unit in COMPONENTS.items():
        output = subprocess.check_output(['systemctl','show',unit+'.service',*[x for p in props for x in ('-p',p)]], text=True, timeout=5)
        values = dict(line.split('=',1) for line in output.splitlines() if '=' in line)
        result.append(point('service_present',int(values.get('LoadState')=='loaded'),component=component))
        if values.get('LoadState')!='loaded':continue
        result.append(point('service_running', int(values.get('ActiveState') in ('active','activating')), component=component))
        result.append(point('service_failed', int(values.get('Result') not in (None,'','success','exec-condition') or values.get('ActiveState')=='failed'), component=component))
        result.append(point('service_condition_skip',int(values.get('Result')=='exec-condition'),component=component))
        for key, metric in [('MemoryCurrent','memory_bytes'),('MemoryPeak','memory_peak_bytes'),('MemoryMax','memory_limit_bytes'),('MemoryHigh','memory_high_bytes'),('TasksCurrent','tasks'),('TasksMax','task_limit'),('ExecMainStatus','last_exit_code')]:
            if values.get(key,'').isdigit():result.append(point('service_'+metric,int(values[key]),component=component))
        cpu_raw=values.get('CPUUsageNSec','')
        cpu=int(cpu_raw)/1e9 if cpu_raw.isdigit() else None
        quota = values.get('CPUQuotaPerSecUSec','')
        if quota.endswith('s') and quota[:-1].replace('.','',1).isdigit():
            result.append(point('service_cpu_limit_cores',float(quota[:-1]),component=component))
        elif quota.endswith('ms') and quota[:-2].replace('.','',1).isdigit():
            result.append(point('service_cpu_limit_cores',float(quota[:-2])/1000,component=component))
        prior = previous.get(component,{})
        if prior and cpu is not None and cpu>=prior['cpu']:
            result.append(point('service_cpu_used_cores',(cpu-prior['cpu'])/max(1,time.time()-prior['time']),component=component))
        if cpu is not None:states[component]={'cpu':cpu,'time':time.time()}
    mainpid=subprocess.check_output(['systemctl','show',COMPONENTS['backfill']+'.service','-p','MainPID','--value'],text=True,timeout=5).strip()
    processes=subprocess.check_output(['ps','-eo','pid=,ppid=,args='],text=True,timeout=5)
    rows=[line.split(None,2) for line in processes.splitlines() if len(line.split(None,2))==3]
    descendants={mainpid} if mainpid!='0' else set()
    while True:
        children={pid for pid,parent,cmd in rows if parent in descendants}
        if children<=descendants:break
        descendants.update(children)
    result.append(point('backfill_waiting_lock',int(any(pid in descendants and cmd.startswith('flock -w ') for pid,parent,cmd in rows))))
    return result, states


def collector_limits():
    import re
    import shlex
    from dotenv import dotenv_values
    result=[]
    for component in ('linkedin','employer','publisher'):
        unit=COMPONENTS[component]+'.service'
        raw=subprocess.check_output(['systemctl','show',unit,'-p','Environment','--value'],text=True,timeout=5)
        values=dict(part.split('=',1) for part in shlex.split(raw) if '=' in part)
        paths=subprocess.check_output(['systemctl','show',unit,'-p','EnvironmentFiles','--value'],text=True,timeout=5)
        for path in re.findall(r'(/[^\s]+)\s+\(ignore_errors=',paths):
            if Path(path).exists():values.update({k:v for k,v in dotenv_values(path).items() if v is not None})
        selected={'linkedin':{'requests':'RUNR_LINKEDIN_MAX_REQUESTS','companies':'RUNR_LINKEDIN_MAX_COMPANIES'},
                  'employer':{'requests':'RUNR_EMPLOYER_MAX_REQUESTS','companies':'RUNR_EMPLOYER_MAX_COMPANIES'},
                  'publisher':{'source_rows':'RUNR_PUBLISHER_SOURCE_ROW_BATCH_SIZE','companies':'RUNR_PUBLISHER_MAX_COMPANIES'}}[component]
        for name,key in selected.items():
            if str(values.get(key,'')).isdigit():result.append(point('configured_limit',int(values[key]),component=component,limit=name))
    return result


def events(state):
    path = Path('/srv/runr/exports/receipts/publisher-timings.jsonl')
    old = state.get('publisher_events', {})
    counts, durations = old.get('counts', {}), old.get('durations', {})
    jobs=old.get('jobs',{})
    inode = path.stat().st_ino
    offset = old.get('offset', 0) if old.get('inode') == inode else 0
    if offset > path.stat().st_size:offset=0
    event_logs = []
    with path.open('rb') as stream:
        stream.seek(offset)
        end = offset + 4*1024*1024
        while stream.tell()<end:
            line=stream.readline()
            if not line or not line.endswith(b'\n'):break
            offset=stream.tell()
            try:item=json.loads(line)
            except ValueError:continue
            action=item.get('action','')
            if action not in ('delivery_batch','publication_batch','large_company_chunk'):continue
            counts[action]=counts.get(action,0)+1
            durations[action]=durations.get(action,0)+float(item.get('duration_seconds') or 0)
            jobs[action]=jobs.get(action,0)+int(item.get('counts',{}).get('jobs',0))
            event_logs.append({'event':'pipeline_batch','timestamp':item.get('timestamp'),'stage':action,
                'seconds':item.get('duration_seconds'),'jobs':int(item.get('counts',{}).get('jobs',0))})
    state['publisher_events']={'inode':inode,'offset':offset,'counts':counts,'durations':durations,'jobs':jobs}
    result=[]
    for stage,count in counts.items():
        result.extend([point('batch_events_total',count,stage=stage),point('batch_duration_seconds_total',durations[stage],stage=stage),point('batch_input_rows_total',jobs.get(stage,0),stage=stage)])
    return result,event_logs


POLICY = Path('/var/lib/runr/storage-policy')


def lifecycle():
    with connect(DB) as db:
        result=[]
        for table, measure in [('application_job_refs','applications'),('application_job_snapshots','versions')]:
            count=db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
            result.append(point('history_records',count,measure=measure))
        missing=db.execute("""SELECT count(*) FROM application_job_refs r
            LEFT JOIN application_job_snapshots s USING(digest) WHERE s.digest IS NULL""").fetchone()[0]
        result.append(point('history_records',missing,measure='missing'))
        return result


def footprint():
    # The storage timer does the expensive inventory. Never walk millions of files per scrape.
    latest=json.loads((POLICY/'footprint.json').read_text())
    if not 0<=time.time()-latest['at']<10800:raise ValueError('stale footprint')
    import astra_capacity
    ages=[point('inventory_seconds',latest['at'],store='operational')]
    if 'releases' in latest['bytes']:
        ages.append(point('inventory_seconds',latest.get('releases_at',latest['at']),store='releases'))
    return ages + [point('collection_margin_bytes',v,store=k) for k,v in astra_capacity.read().items()] + [
            point('footprint_bytes',v,store=k) for k,v in latest['bytes'].items()
            if k in ('objects','telemetry','logs','backups','exports','releases','collections','alloy')]


def active_queue(db):
    result=[]
    active={}
    for state,count,created in db.execute("""SELECT q.state,count(*),min(nullif(v.created_at,'')) FROM job_enrichment_queue q
        JOIN canonical_jobs j ON j.current_version_id=q.version_id
        LEFT JOIN job_posting_versions v ON v.version_id=q.version_id
        WHERE j.lifecycle_state='active'
        GROUP BY q.state"""):
        label=state if state in {'completed','pending','processing','review_required','inactive','superseded','failed'} else 'other'
        if created and label in {'pending','processing','review_required','failed'}:
            result.append(point('waiting_version_seconds',datetime.fromisoformat(created).timestamp(),state=label))
        active[label]=active.get(label,0)+count
    result.extend(point('active_enrichment_jobs',n,state=k) for k,n in active.items())
    return result


def operations():
    result=[]
    with connect(PRIORITY_DB) as db:
        recent=db.execute("""SELECT count(*),COALESCE(sum(focus_jobs),0) FROM employer_collection_round_members
            WHERE state='completed' AND finished_at>=? AND focus_jobs>0""",
            ((datetime.now(timezone.utc)-timedelta(hours=1)).isoformat(),)).fetchone()
        result.extend(point('delivery_last_hour',value,measure=key)
                      for key,value in zip(('batches','observations'),recent))
        stamp=db.execute('SELECT max(finished_at) FROM employer_collection_round_members WHERE usable_jobs>0').fetchone()[0]
        if stamp:
            result.append(point('last_useful_seconds',datetime.fromisoformat(stamp).timestamp()))
    with connect(DB) as db:
        result.extend(active_queue(db))
        stamp=db.execute("SELECT min(evaluated_at) FROM acquisition_publication_queue WHERE status='pending'").fetchone()[0]
        if stamp:
            result.append(point('oldest_pending_seconds',datetime.fromisoformat(stamp).timestamp()))
    for role in ('linkedin','employer'):
        result.append(point('owner_pause',int(Path('/etc/runr',role+'-owner-paused.json').exists()),source=role))
    for role in ('priority-employer','job-availability','acquisition-publisher','job-descriptions','job-lifecycle','catalog-storage-maintenance','storage-policy-files','storage-policy-database','storage-policy-objects'):
        state=subprocess.check_output(['systemctl','show','runr-'+role+'.timer','-p','ActiveState','--value'],text=True,timeout=4).strip()
        result.append(point('timer_active',int(state=='active'),component=role))
    for mode in ('files','database','objects'):
        path=POLICY/(mode+'-latest.json')
        if not path.exists():continue
        info=json.loads(path.read_text())
        if not info.get('apply'):continue
        result.append(point('sweep_seconds',info['finished_at'],store=mode))
        if mode=='database' and 'terminal' in info:
            result.append(point('terminal_released',info['terminal']['released']))
        if mode=='objects':
            for key in ('listed_objects','unreferenced_old_objects','deleted_objects'):
                result.append(point('object_sweep',info[key],measure=key))
        if 'reclaimed_bytes' in info:
            result.append(point('sweep_bytes',info['reclaimed_bytes'],store=mode))
    return result


def recovery():
    receipt=json.loads((POLICY/'recovery-verified.json').read_text())
    if not receipt['full_offhost_readback_verified']:raise ValueError('unverified')
    return [point('recovery_seconds',receipt[field],measure=field) for field in ('created_at','verified_at')]


def collector():
    path=PRIORITY_DB.parent/'priority-transport.json'
    receipt=json.loads(path.read_text())
    result=[point('collector_seconds',path.stat().st_mtime)]
    result.extend(point('collector_attempts',receipt[k],measure=k) for k in ('requests','retries','throttles','failures','attempted'))
    result.append(point('collector_bytes',receipt['response_bytes']))
    result.append(point('ready_lag_seconds',receipt['ready_lag']))
    result.extend(point('collector_pool',v,measure=k) for k,v in receipt['proxy'].items()
                  if k in ('listed','eligible','cooling','exhausted','quarantined','refresh_errors'))
    return result


def outbox():
    with connect(PRIORITY_DB) as db:
        count,size,stamp=db.execute('SELECT count(*),coalesce(sum(length(payload)),0),min(observed_at) FROM employer_outbox').fetchone()
        result=[point('outbox_batches',count),point('outbox_bytes',size)]
        if stamp:result.append(point('outbox_since_seconds',datetime.fromisoformat(stamp).timestamp()))
        return result


def transport():
    path=Path('/srv/runr/ops/job-quality-20261113/availability-rounds/receipt.json')
    receipt=json.loads(path.read_text())
    result=[point('probe_seconds',path.stat().st_mtime)]
    result.extend(point('probe_attempts',receipt[k],measure=k) for k in ('requests','retries','throttles','stale','checked_jobs'))
    result.append(point('probe_bytes',receipt['response_bytes']))
    result.extend(point('proxy_members',v,measure=k) for k,v in receipt['proxy'].items()
                  if k in ('listed','eligible','cooling','exhausted','quarantined','refresh_errors'))
    return result


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    state_path=OUT/'e2e.json'
    try:state=json.loads(state_path.read_text())
    except (OSError,ValueError):state={}
    sections=state.get('sections',{})
    now=time.time()
    logs=[]
    for name,fn in [('provider',provider),('footprint',footprint),('collector',collector),('outbox',outbox),('operations',operations),('history',lifecycle),('recovery',recovery),('transport',transport),('eligibility',eligibility),('collection',collection),('employer_rounds',employer_rounds),('availability',availability),('collector_limits',collector_limits),('sources',sources),('catalog',catalog),('gate',gate),('enrichment',enrichment),('visibility',visibility),('budget',budget),('storage',storage)]:
        start=time.monotonic()
        try:
            metrics=fn();sections[name]={'up':1,'timestamp':time.time(),'metrics':metrics}
            error=''
        except Exception as e:
            sections.setdefault(name,{'timestamp':0,'metrics':[]})['up']=0;error=type(e).__name__
        logs.append({'event':'pipeline_snapshot','timestamp':datetime.now(timezone.utc).isoformat(),
            'stage':name,'up':sections[name]['up'],'error_class':error,'seconds':round(time.monotonic()-start,3)})
    try:
        metrics, state['resources']=resources(state.get('resources',{}))
        sections['resources']={'up':1,'timestamp':time.time(),'metrics':metrics}
    except Exception as e:
        sections.setdefault('resources',{'timestamp':0,'metrics':[]})['up']=0
        logs.append({'event':'pipeline_snapshot','stage':'resources','up':0,'error_class':type(e).__name__})
    try:
        metrics, event_logs=events(state);logs.extend(event_logs)
        sections['events']={'up':1,'timestamp':time.time(),'metrics':metrics}
    except Exception as e:
        sections.setdefault('events',{'timestamp':0,'metrics':[]})['up']=0
    state['sections']=sections
    lines=[f'runr_e2e_observer_timestamp_seconds {now}']
    for name,section in sections.items():
        merged={}
        for item in [point('section_up',section['up'],stage=name),point('section_timestamp_seconds',section['timestamp'],stage=name),*(section['metrics'] if section['up'] else [])]:
            if not isinstance(item['value'],(int,float)) or not math.isfinite(item['value']):continue
            key=(item['name'],tuple(sorted(item['labels'].items())))
            if key in merged:merged[key]['value']+=item['value']
            else:merged[key]=dict(item)
        for item in merged.values():
            labels=','.join(f'{k}={json.dumps(str(v))}' for k,v in sorted(item['labels'].items()))
            lines.append(item['name']+('{'+labels+'}' if labels else '')+' '+str(item['value']))
    for path,content in [(OUT/'e2e.prom','\n'.join(lines)+'\n'),(state_path,json.dumps(state))]:
        temp=path.with_suffix('.tmp');temp.write_text(content);temp.chmod(0o644);temp.replace(path)
    logpath=OUT/'e2e-events.jsonl'
    if logpath.exists() and logpath.stat().st_size>2*1024*1024:
        logpath.replace(OUT/'e2e-events.previous.jsonl')
    with logpath.open('a') as stream:
        for entry in logs[:64]:stream.write(json.dumps(entry)+'\n')
    logpath.chmod(0o644)
    print(json.dumps({'event':'e2e_observer_complete','sections':{k:v['up'] for k,v in sections.items()},'seconds':round(time.time()-now,3)}))


if __name__=='__main__':main()
