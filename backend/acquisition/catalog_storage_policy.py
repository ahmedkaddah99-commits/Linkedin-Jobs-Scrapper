"""Bounded hot storage. Current evidence and customer references are pins.

All catalog ingesters share a lock with garbage collection, so an old object
cannot be removed between its reuse and the transaction that references it.
"""
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timedelta, timezone
from functools import wraps
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import threading

_lock_state = threading.local()

@contextmanager
def catalog_lock(*, exclusive=False):
    name = os.getenv('RUNR_CATALOG_MAINTENANCE_LOCK', '')
    if not name:
        yield
        return
    if getattr(_lock_state,'name',None)==(os.getpid(),name):
        if exclusive and not _lock_state.exclusive:
            raise RuntimeError('cannot upgrade a catalog reader lock')
        yield
        return
    with open(name, 'a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            if lock.tell() == 0:
                lock.write(b'0'); lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        _lock_state.name=(os.getpid(),name)
        _lock_state.exclusive=exclusive
        try:
            yield
        finally:
            _lock_state.name=None
            if os.name == 'nt':
                lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def catalog_writer(function):
    @wraps(function)
    def locked(*args, **kwargs):
        with catalog_lock():
            return function(*args, **kwargs)
    return locked


def prune_observations(path, *, apply=False, max_seconds=90, batch_size=1000, now=None):
    """Remove superseded, unreferenced observations; never rewrite source evidence.

    The newest observation per job/source, every version's source, paid evidence,
    all other explicit observation references, and nonterminal cycles survive.
    A 24-hour diagnostic window applies even to otherwise redundant observations.
    """
    from backend.acquisition.storage_retention import _SOURCE_REFS, _TERMINAL
    if not 1 <= batch_size <= 10000 or max_seconds <= 0:
        raise ValueError('invalid maintenance bounds')
    current = now or datetime.now(timezone.utc)
    cutoff = (current-timedelta(days=1)).isoformat()
    started = time.monotonic()
    receipt = {'deleted_observations': 0, 'apply': apply, 'history_hours': 24}
    with catalog_lock(exclusive=True), sqlite3.connect(path, timeout=30) as db:
        acquired = time.monotonic()
        receipt['lock_wait_seconds'] = round(acquired-started, 3)
        deadline = acquired+max_seconds
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        if apply:
            db.execute(f'''DELETE FROM job_source_observation_presence WHERE observed_at<?
                AND cycle_id IN (SELECT cycle_id FROM acquisition_cycles WHERE status IN {_TERMINAL})
                AND cycle_id NOT IN (SELECT cycle_id FROM acquisition_publications)
                AND cycle_id NOT IN (SELECT cycle_id FROM admin_job_imports)''',
                ((current-timedelta(days=7)).isoformat(),))
            db.commit()
        db.execute('CREATE TEMP TABLE policy_pins(id TEXT PRIMARY KEY) WITHOUT ROWID')
        db.execute('''INSERT OR IGNORE INTO policy_pins SELECT observation_id FROM (
            SELECT observation_id,row_number() OVER(PARTITION BY canonical_job_id,target_id
                ORDER BY observed_at DESC,observation_id DESC) AS position
            FROM job_source_observations) WHERE position=1''')
        for table, column in _SOURCE_REFS:
            db.execute(f'INSERT OR IGNORE INTO policy_pins SELECT "{column}" FROM "{table}" WHERE "{column}"!=\'\'')
        # Owner/workspace/run payloads can contain source IDs inside arrays.
        # They need the same protection as explicit engine reference columns.
        for (table,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall():
            if table.startswith(('acquisition_','canonical_','company_','job_source_','job_posting_')):
                continue
            for column in db.execute(f'PRAGMA table_info("{table}")').fetchall():
                name=column[1]
                if name.endswith('_json'):
                    db.execute(f'''INSERT OR IGNORE INTO policy_pins SELECT o.observation_id
                        FROM "{table}" r,json_tree(CASE WHEN json_valid(r."{name}") THEN r."{name}" ELSE '{{}}' END) tree
                        JOIN job_source_observations o ON o.observation_id=tree.value
                        WHERE tree.type='text' ''')
        # The unique target/cycle/external index covers cycle_id and rowid.
        # Avoid fetching hundreds of thousands of multi-page JSON records.
        db.execute('CREATE TEMP TABLE live_rows(id INTEGER PRIMARY KEY)')
        db.execute(f'''INSERT INTO live_rows SELECT rowid
            FROM job_source_observations INDEXED BY sqlite_autoindex_job_source_observations_2
            WHERE cycle_id IN (SELECT cycle_id FROM acquisition_cycles WHERE status NOT IN {_TERMINAL})''')
        db.execute('''INSERT OR IGNORE INTO policy_pins SELECT observation_id
            FROM job_source_observations WHERE rowid IN (SELECT id FROM live_rows)''')
        db.execute('CREATE TEMP TABLE obsolete(id INTEGER PRIMARY KEY)')
        db.execute('''INSERT INTO obsolete SELECT o.rowid FROM job_source_observations o
            INDEXED BY idx_job_source_observations_pair_latest
            WHERE observed_at<? AND NOT EXISTS(SELECT 1 FROM policy_pins p WHERE p.id=o.observation_id)''',(cutoff,))
        receipt['candidate_count']=db.execute('SELECT count(*) FROM obsolete').fetchone()[0]
        db.commit()
        last = -1
        # Mandatory reference scanning may consume the entire soft time slice.
        # Always allow one bounded transaction before yielding to the next tick.
        receipt['scan_seconds'] = round(time.monotonic()-acquired, 3)
        while last == -1 or time.monotonic() < deadline:
            rows = db.execute('SELECT id FROM obsolete WHERE id>? ORDER BY id LIMIT ?', (last,batch_size)).fetchall()
            if not rows:
                receipt['complete'] = True
                break
            if not apply:
                receipt['candidate_window'] = len(rows)
                break
            trigger = db.execute("SELECT sql FROM sqlite_schema WHERE name='trg_job_source_observations_immutable_delete'").fetchone()
            if not trigger:
                raise RuntimeError('observation delete guard missing')
            try:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DROP TRIGGER trg_job_source_observations_immutable_delete')
                db.executemany('DELETE FROM job_source_observations WHERE rowid=?', rows)
                db.execute(trigger[0])
                db.commit()
            except BaseException:
                db.rollback()
                raise
            last = rows[-1][0]
            receipt['deleted_observations'] += len(rows)
            if receipt['deleted_observations'] == receipt['candidate_count']:
                receipt['complete'] = True
                break
        if not receipt.get('complete'):
            receipt.update(complete=False, stopped='time_slice' if apply else 'dry_run')
        receipt['pinned_observations'] = db.execute('SELECT count(*) FROM policy_pins').fetchone()[0]
        receipt['reusable_bytes'] = db.execute('PRAGMA freelist_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0]
    return receipt


def referenced_evidence(db):
    """Find references in every valid JSON column, including nested AI metadata."""
    references = set()
    tables = db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()
    for (table,) in tables:
        for column in db.execute(f'PRAGMA table_info("{table}")').fetchall():
            name = column[1]
            if not name.endswith('_json') and (table,name)!=('application_job_snapshots','details'):
                continue
            sql = f'''SELECT DISTINCT tree.value FROM "{table}" r,
                json_tree(CASE WHEN json_valid(r."{name}") THEN r."{name}" ELSE '{{}}' END) tree
                WHERE (instr(r."{name}",'evidence') OR instr(r."{name}",char(92)||'u'))
                  AND tree.type='text' AND tree.value GLOB 'private/catalog/evidence/*' '''
            references.update(row[0] for row in db.execute(sql))
    return references


def prune_versions(path, *, apply=False, now=None, batch_size=1000):
    """Current/previous versions plus every external reference, including paid AI.

    Version quality annotations and completed enrichment queue entries are
    rebuildable metadata, not pins. Customer JSON references are also protected.
    """
    current=now or datetime.now(timezone.utc)
    cutoff=(current-timedelta(days=7)).isoformat()
    with catalog_lock(exclusive=True),sqlite3.connect(path,timeout=30) as db:
        db.execute('PRAGMA foreign_keys=ON');db.execute('PRAGMA temp_store=MEMORY')
        db.execute('CREATE TEMP TABLE version_pins(id TEXT PRIMARY KEY) WITHOUT ROWID')
        db.execute('INSERT OR IGNORE INTO version_pins SELECT current_version_id FROM canonical_jobs')
        db.execute('''INSERT OR IGNORE INTO version_pins SELECT version_id FROM (
            SELECT version_id,row_number() OVER(PARTITION BY canonical_job_id
                ORDER BY version_number DESC) AS position FROM job_posting_versions) WHERE position<=2''')
        for (table,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall():
            columns=[r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
            queues={'job_enrichment_queue','profile_job_fact_queue','acquisition_publication_queue'}
            if table not in {'job_posting_versions','acquisition_version_quality'}:
                for column in ('version_id','job_version_id'):
                    if column in columns:
                        condition=''
                        if table in queues:
                            status='state' if 'state' in columns else 'status' if 'status' in columns else None
                            if table=='profile_job_fact_queue' and not status:
                                # Rebuildable dirty bit without a worker lease.
                                condition=' WHERE 0'
                            elif status:
                                condition=f" WHERE {status} NOT IN ('superseded','completed','failed','rejected','published','cancelled')"

                        db.execute(f'INSERT OR IGNORE INTO version_pins SELECT "{column}" FROM "{table}"'+condition)
            if table in {'job_posting_versions','acquisition_version_quality',*queues}:
                continue
            for column in columns:
                if not column.endswith('_json'):continue
                # Covers owner runs/workspaces/tracker bindings without assuming
                # one particular serialized payload layout.
                db.execute(f'''INSERT OR IGNORE INTO version_pins SELECT tree.value FROM "{table}" r,
                    json_tree(CASE WHEN json_valid(r."{column}") THEN r."{column}" ELSE '{{}}' END) tree
                    WHERE r."{column}" LIKE '%version_id%'
                      AND tree.key IN ('version_id','job_version_id','current_version_id') AND tree.type='text' ''')
        rows=db.execute('''SELECT version_id FROM job_posting_versions v WHERE created_at<?
            AND NOT EXISTS(SELECT 1 FROM version_pins p WHERE p.id=v.version_id) LIMIT ?''',(cutoff,batch_size)).fetchall()
        db.commit()
        if apply and rows:
            guard=db.execute("SELECT sql FROM sqlite_schema WHERE name='trg_job_posting_versions_immutable_delete'").fetchone()
            if not guard:raise RuntimeError('version delete guard missing')
            try:
                db.execute('BEGIN IMMEDIATE');db.execute('DROP TRIGGER trg_job_posting_versions_immutable_delete')
                db.executemany('DELETE FROM acquisition_version_quality WHERE version_id=?',rows)
                for table in ('job_enrichment_queue','profile_job_fact_queue','acquisition_publication_queue'):
                    columns=[r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
                    if 'version_id' in columns:
                        db.executemany(f'DELETE FROM "{table}" WHERE version_id=?',rows)
                db.executemany('DELETE FROM job_posting_versions WHERE version_id=?',rows)
                db.execute(guard[0]);db.commit()
            except BaseException:db.rollback();raise
    return {'deleted_versions':len(rows) if apply else 0,'candidate_versions':len(rows),'previous_versions':1}


def prune_cycle_history(path, *, apply=False, now=None, batch_size=1000):
    """Seven-day terminal diagnostics; preserve sources, publications and costs."""
    from backend.acquisition.storage_retention import _TERMINAL
    cutoff=((now or datetime.now(timezone.utc))-timedelta(days=7)).isoformat()
    with catalog_lock(exclusive=True),sqlite3.connect(path,timeout=30) as db:
        db.execute('PRAGMA foreign_keys=ON');db.execute('PRAGMA temp_store=MEMORY')
        rows=db.execute(f'''SELECT c.cycle_id FROM acquisition_cycles c
            WHERE c.status IN {_TERMINAL} AND c.updated_at<?
              AND c.cycle_id NOT IN (SELECT cycle_id FROM job_source_observations)
              AND c.cycle_id NOT IN (SELECT cycle_id FROM acquisition_publications)
              AND c.cycle_id NOT IN (SELECT cycle_id FROM acquisition_ingest_batches)
              AND c.cycle_id NOT IN (SELECT last_cycle_id FROM job_source_states)
              AND c.cycle_id NOT IN (SELECT execution_id FROM acquisition_rule_outputs)
              AND NOT EXISTS(SELECT 1 FROM acquisition_requests r WHERE r.cycle_id=c.cycle_id
                  AND r.uncertain_external_outcome=1)
            LIMIT ?''',(cutoff,batch_size)).fetchall()
        totals={}
        rollups=[]
        if apply and rows:
            db.execute('BEGIN IMMEDIATE')
            marks=','.join('?' for _ in rows)
            rollups=db.execute(f'''SELECT substr(created_at,1,10),count(*),sum(actual_requests),sum(actual_credits),
                sum(jobs_observed),sum(jobs_new),sum(jobs_updated)
                FROM acquisition_cycles WHERE cycle_id IN ({marks}) GROUP BY substr(created_at,1,10)''',
                [r[0] for r in rows]).fetchall()
            for table in ('acquisition_requests','acquisition_target_attempts','acquisition_budget_reservations',
                          'acquisition_quality_events','acquisition_job_rejections','acquisition_stage_results',
                          'acquisition_tasks','acquisition_cycles'):
                columns=[r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
                if 'cycle_id' in columns:
                    before=db.total_changes
                    db.executemany(f'DELETE FROM "{table}" WHERE cycle_id=?',rows)
                    totals[table]=db.total_changes-before
            db.commit()
    return {'deleted_cycles':len(rows) if apply else 0,'candidate_cycles':len(rows),'deleted_rows':totals,'history_days':7,'daily_rollups':rollups}


def collect_evidence_garbage(path, storage, bucket, *, apply=False, max_seconds=120,
                             now=None, cursor_path=None, recovery_floor=None):
    """Only private/catalog/evidence, seven-day grace, live reference pins.

    Inventory uses one read snapshot. If any tracked orphan is eligible,
    fence the entire reference scan and deletion against concurrent reuse.
    """
    current = now or datetime.now(timezone.utc)
    cutoff = current-timedelta(days=7)
    delete_before=min(cutoff.timestamp(),recovery_floor) if recovery_floor is not None else cutoff.timestamp()
    prefix = 'private/catalog/evidence/'
    receipt = {'deleted_objects': 0, 'deleted_bytes': 0, 'apply': apply}
    orphan_path=Path(cursor_path).with_suffix('.orphans.sqlite3') if apply and cursor_path else ':memory:'
    with closing(sqlite3.connect(orphan_path)) as orphans, ExitStack() as stack:
        orphans.execute('CREATE TABLE IF NOT EXISTS orphans(key TEXT PRIMARY KEY, first_unreferenced_at REAL NOT NULL) WITHOUT ROWID')
        # Freeze the decision before reading any references. Even a concurrent
        # cursor update must never turn an inventory pass into a deleting pass.
        can_delete = bool(apply and orphans.execute(
            'SELECT 1 FROM orphans WHERE first_unreferenced_at < ? LIMIT 1',
            (delete_before,)).fetchone())
        receipt['deletion_enabled'] = can_delete
        started = time.monotonic()
        if can_delete:
            stack.enter_context(catalog_lock(exclusive=True))
        acquired = time.monotonic()
        receipt['lock_wait_seconds'] = round(acquired-started, 3)
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as db:
            db.execute('BEGIN')
            references = referenced_evidence(db)
        receipt['scan_seconds'] = round(time.monotonic()-acquired, 3)
        orphans.executemany('DELETE FROM orphans WHERE key=?',((key,) for key in references))
        orphans.commit()
        deadline = time.monotonic()+max_seconds
        receipt['referenced_objects'] = len(references)
        receipt['listed_objects'] = receipt['unreferenced_old_objects'] = 0
        token = None
        if cursor_path and Path(cursor_path).exists():
            token = json.loads(Path(cursor_path).read_text()).get('continuation_token')
        while time.monotonic() < deadline:
            options = {'Bucket': bucket, 'Prefix': prefix, 'MaxKeys': 1000}
            if token:
                options['ContinuationToken'] = token
            page = storage.list_objects_v2(**options)
            candidates = [o for o in page.get('Contents', [])
                          if o['Key'].startswith(prefix) and o['Key'] not in references
                          and o['LastModified'] < cutoff]
            receipt['listed_objects'] += len(page.get('Contents', []))
            receipt['unreferenced_old_objects'] += len(candidates)
            if apply:
                # Seven days since first observed unreferenced, not merely since
                # creation. Recently superseded evidence can still be needed by
                # the seven daily off-host database recovery generations.
                orphans.executemany('INSERT OR IGNORE INTO orphans VALUES(?,?)',
                    ((o['Key'],current.timestamp()) for o in candidates))
                orphans.commit()
                if can_delete:
                    candidates=[o for o in candidates if orphans.execute(
                        'SELECT 1 FROM orphans WHERE key=? AND first_unreferenced_at < ?',
                        (o['Key'],delete_before)).fetchone()]
            if can_delete and candidates:
                response = storage.delete_objects(Bucket=bucket, Delete={
                    'Objects': [{'Key': o['Key']} for o in candidates], 'Quiet': True})
                if response.get('Errors'):
                    raise RuntimeError('catalog object deletion returned errors')
                receipt['deleted_objects'] += len(candidates)
                receipt['deleted_bytes'] += sum(o['Size'] for o in candidates)
                orphans.executemany('DELETE FROM orphans WHERE key=?',((o['Key'],) for o in candidates))
                orphans.commit()
            token = page.get('NextContinuationToken') if page.get('IsTruncated') else None
            if apply and cursor_path:
                target = Path(cursor_path); target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_suffix('.tmp')
                temporary.write_text(json.dumps({'continuation_token': token}))
                temporary.replace(target)
            if not token:
                receipt['complete'] = True
                break
    return receipt


def finish_collection_batch(folder, *, failed=False):
    """A committed import already owns its source; keep only compact receipts."""
    folder = Path(folder)
    if not failed:
        for name in ('raw_records', 'cache', 'progress'):
            path = folder/name
            if path.exists() and not path.is_symlink():
                shutil.rmtree(path)
        for path in folder.glob('*-focus.jsonl'):
            if path.is_file() and not path.is_symlink():
                path.unlink()
        for path in (folder/'companies').glob('*.json'):
            receipt = json.loads(path.read_text())
            receipt = {k:v for k,v in receipt.items() if k not in {'jobs','exclusions'}}
            receipt['source_payloads_retained_in_catalog'] = True
            path.write_text(json.dumps(receipt))
    (folder/'storage-policy.json').write_text(json.dumps({
        'completed_at': time.time(), 'failed': failed,
        'payloads_discarded_after_import': not failed}))


def prune_directories(root, *, keep=2, days=0, protected=(), apply=False, now=None, max_bytes=None):
    """Explicit root only; refuse symlink traversal and preserve named pins."""
    root = Path(root).resolve()
    current = time.time() if now is None else now
    pins = {Path(p).resolve() for p in protected}
    pins.update(p.resolve() for p in root.iterdir() if p.is_symlink())
    folders = sorted((p for p in root.iterdir() if p.is_dir() and not p.is_symlink()),
                     key=lambda p:p.stat().st_mtime, reverse=True)
    pins.update(folders[:keep])
    sizes={}
    if max_bytes is not None:
        for folder in folders:
            sizes[folder]=sum(p.stat().st_size for p in folder.rglob('*') if p.is_file() and not p.is_symlink())
    total=sum(sizes.values())
    removed=[]
    for folder in reversed(folders):
        over_budget=max_bytes is not None and total>max_bytes
        if folder.resolve() in pins or (not over_budget and current-folder.stat().st_mtime < days*86400):
            continue
        if (folder/'storage-policy.json').exists():
            info=json.loads((folder/'storage-policy.json').read_text())
            if not over_budget and info.get('failed') and current-info['completed_at'] < 86400:
                continue
        assert folder.parent==root and not folder.is_symlink()
        if apply:
            shutil.rmtree(folder)
        total-=sizes.get(folder,0)
        removed.append(folder.name)
    return {'directories':removed,'apply':apply}


def live_release_references():
    """Effective units, their environment files, nginx and live process cwd pins.

    Inspect values internally; return paths only, never environment secrets.
    """
    import re
    import subprocess
    text = subprocess.check_output(['systemctl','list-unit-files','--no-legend','runr*.service'],text=True)
    units=[line.split()[0] for line in text.splitlines() if line.split()]
    retired={'runr-api.service','runr-worker.service','runr-acquisition-worker.service','runr-acquisition-cycle.service','runr-acquisition-export.service'}
    if not Path('/etc/runr/allow-retired-runtime').exists():
        units=[u for u in units if u not in retired or not Path('/etc/systemd/system/'+u+'.d/zzzzzzzzzzzzzzzzzzzzzz-storage-policy.conf').exists()]
    values=subprocess.check_output(['systemctl','show',*units,'-p','WorkingDirectory','-p','ExecStart','-p','EnvironmentFiles'],text=True)
    envfiles=re.findall(r'(/[^ ;{}]+) \(ignore_errors=',values)
    for name in envfiles:
        path=Path(name)
        if path.is_file():values+='\n'+path.read_text(errors='replace')
    result=subprocess.run(['nginx','-T'],capture_output=True,text=True)
    result.check_returncode()
    values+='\n'+result.stdout
    for path in Path('/proc').glob('[0-9]*/cwd'):
        try:values+='\n'+str(path.resolve(strict=True))
        except (OSError,RuntimeError):pass
    for path in Path('/srv/runr').glob('*'):
        if path.is_symlink():values+='\n'+str(path.resolve())
    paths=set(re.findall(r'/srv/runr/releases/[^/\s\"\';}]+',values))
    manifests=set(re.findall(r'/srv/runr/shared/inputs/manifest-generations/[^/\s\"\';}]+',values))
    return paths,manifests


def effective_service_environment(unit):
    """Read the effective serving binding without exposing credential values."""
    import re,shlex,subprocess
    from dotenv import dotenv_values
    env={}
    values=subprocess.check_output(['systemctl','show',unit,'-p','Environment','--value'],text=True)
    for item in shlex.split(values):
        if '=' in item:
            key,value=item.split('=',1);env[key]=value
    values=subprocess.check_output(['systemctl','show',unit,'-p','EnvironmentFiles','--value'],text=True)
    for name in re.findall(r'(/\S+)\s+\(ignore_errors=',values):
        if Path(name).exists():env.update({k:v for k,v in dotenv_values(name).items() if v is not None})
    return env


def prune_operational_files(*, apply=False, root=Path('/srv/runr')):
    """Fixed owned directories; customer data and object storage are excluded."""
    releases,manifests=live_release_references()
    receipt={}
    root=Path(root).resolve()
    manifest_root=root/'shared/inputs/manifest-generations'
    if manifest_root.exists():
        outer=root/'shared/inputs/active-manifest'
        receipt['manifests']=prune_directories(manifest_root,keep=2,protected=[*manifests,outer.resolve()],apply=apply)
    registry=root/'state/priority-employers.sqlite3'
    evidence=[]
    if registry.exists():
        with sqlite3.connect('file:'+registry.as_posix()+'?mode=ro',uri=True) as db:
            evidence=[Path(r[0]).parent.parent for r in db.execute('SELECT evidence_file FROM priority_employers WHERE enabled=1 AND evidence_file!=\'\'')]
    rounds=root/'ops/employer-focus-20261113/rounds'
    if rounds.exists():
        # A batch can run for 15 minutes; no current/incomplete batch is touched.
        recent=[p for p in rounds.iterdir() if p.is_dir() and time.time()-p.stat().st_mtime<1200]
        receipt['collection_batches']=prune_directories(rounds,keep=2,days=1,protected=[*evidence,*recent],apply=apply,max_bytes=1024**3)
        # A registry receipt can pin an old directory. It pins only its compact
        # status, never failed raw payloads beyond the 24-hour diagnostic limit.
        compacted=[]
        for folder in {Path(p).resolve() for p in evidence} | {p.parent.resolve() for p in rounds.glob('*/storage-policy.json') if not p.parent.is_symlink()}:
            if folder.parent!=rounds.resolve() or not folder.is_dir() or folder.is_symlink():continue
            if time.time()-folder.stat().st_mtime<86400:continue
            policy=folder/'storage-policy.json'
            if policy.exists() and json.loads(policy.read_text()).get('payloads_discarded_after_import'):continue
            if apply:finish_collection_batch(folder)
            compacted.append(folder.name)
        receipt['compacted_pinned_batches']=compacted
    availability=root/'ops/job-quality-20261113/availability-rounds'
    if availability.exists():
        receipt['availability']=prune_directories(availability,keep=2,days=1,apply=apply)
    release_root=root/'releases'
    if release_root.exists():
        # A patch overlay shares dependencies with its base. Keep that exact
        # prior runtime as the rollback for each serving role.
        for current in list(releases):
            manifest=Path(current)/'storage-policy-overlay.json'
            if manifest.exists():
                previous=json.loads(manifest.read_text()).get('base_release','')
                if previous and Path(previous).parent==release_root:releases.add(previous)
        archive=Path('/var/lib/runr/storage-policy/code-recovery-verified.json')
        recovery=json.loads(archive.read_text()) if archive.exists() else {}
        covered=set(recovery.get('archived_releases',[])) if recovery.get('full_offhost_readback_verified') else set()
        covered={name for name in covered if name.startswith(('acquisition-','publication-recovery-','catalog-storage-',
                  'description-','job-quality-','catchup-'))}
        # The preceding base is an executable rollback, including environment files.
        for marker in release_root.glob('astra-*/storage-policy-overlay.json'):
            metadata=json.loads(marker.read_text())
            if metadata.get('base_release'):releases.add(metadata['base_release'])
        for path in release_root.iterdir():
            if path.name in covered and path.stat().st_mtime>recovery['created_at']:
                releases.add(str(path))
        # Unmanaged or newly created releases must be archived before retirement.
        releases.update(str(p) for p in release_root.iterdir() if p.is_dir() and p.name not in covered)
        receipt['releases']=prune_directories(release_root,keep=1,protected=releases,apply=apply)
    # Current source outputs/receipts remain pinned. Historical rehearsal dirs expire.
    exports=root/'exports'
    if exports.exists():
        protected=[exports/p for p in ('employer','linkedin','combined','receipts')]
        receipt['export_directories']=prune_directories(exports,keep=2,days=7,protected=protected,apply=apply)
        for name in ('linkedin','employer','combined'):
            generations=exports/name/'generations'
            if generations.exists():
                receipt[name+'_export_generations']=prune_directories(generations,keep=2,apply=apply)
    return receipt
