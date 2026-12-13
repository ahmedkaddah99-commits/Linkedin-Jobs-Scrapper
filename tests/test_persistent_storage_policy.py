from datetime import datetime, timedelta, timezone
import json
import sqlite3
from unittest.mock import Mock

import pytest

from backend.acquisition.catalog_storage_policy import (
    finish_collection_batch, prune_directories, prune_observations,
    collect_evidence_garbage,
    prune_versions, prune_cycle_history,
)
from tests.test_catalog_storage_writers import _store, _snapshot


def test_observation_retention_preserves_current_versions_and_current_sources(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    store.ingest_snapshots_bulk([_snapshot()])
    with sqlite3.connect(store.db_path if hasattr(store, 'db_path') else tmp_path/'catalog.db') as db:
        row = db.execute('SELECT * FROM job_source_observations').fetchone()
        columns = [r[1] for r in db.execute('PRAGMA table_info(job_source_observations)')]
        original = dict(zip(columns, row))
        # An older unreferenced poll duplicates the source content.
        old = {**original, 'observation_id':'redundant', 'cycle_id':'old',
               'observed_at':'2026-09-01T00:00:00+00:00'}
        db.execute('INSERT INTO job_source_observations('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',
                   tuple(old[k] for k in columns))
    path=tmp_path/'catalog.db'
    dry=prune_observations(path, now=datetime(2026,12,1,tzinfo=timezone.utc))
    assert dry['candidate_window']==1
    result=prune_observations(path, apply=True, now=datetime(2026,12,1,tzinfo=timezone.utc))
    assert result['deleted_observations']==1
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT count(*) FROM job_source_observations').fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM job_posting_versions').fetchone()[0]==1
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            db.execute('DELETE FROM job_source_observations')


def test_successful_batch_discards_payloads_but_keeps_compact_source_receipt(tmp_path):
    (tmp_path/'raw_records').mkdir();(tmp_path/'raw_records'/'job.json').write_text('raw')
    (tmp_path/'cache').mkdir();(tmp_path/'42-focus.jsonl').write_text('import')
    (tmp_path/'companies').mkdir()
    (tmp_path/'companies'/'42.json').write_text(json.dumps({'status':{'status':'partial'},'jobs':[{'html':'large'}],'exclusions':['large']}))
    finish_collection_batch(tmp_path)
    assert not (tmp_path/'raw_records').exists()
    assert not (tmp_path/'42-focus.jsonl').exists()
    receipt=json.loads((tmp_path/'companies'/'42.json').read_text())
    assert 'jobs' not in receipt and 'status' in receipt


def test_failed_batch_preserves_debug_inputs_for_one_day(tmp_path):
    folder=tmp_path/'failed';folder.mkdir();(folder/'raw_records').mkdir()
    finish_collection_batch(folder, failed=True)
    assert (folder/'raw_records').exists()
    assert prune_directories(tmp_path, keep=0, apply=True)['directories']==[]
    import time
    assert prune_directories(tmp_path,keep=0,apply=True,now=time.time()+86401)['directories']==['failed']


def test_directory_retention_preserves_active_link_and_explicit_reference(tmp_path):
    for name in ('old','active','pinned','latest'):(tmp_path/name).mkdir()
    # Junction/symlink creation requires elevated privileges on some Windows hosts.
    protected=[tmp_path/'active',tmp_path/'pinned']
    result=prune_directories(tmp_path,keep=0,protected=protected,apply=True)
    assert set(result['directories'])=={'old','latest'}
    assert (tmp_path/'active').exists() and (tmp_path/'pinned').exists()


def test_object_gc_keeps_referenced_young_and_other_namespace_objects(tmp_path):
    path=tmp_path/'gc.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE evidence(payload_json TEXT)')
        db.execute('INSERT INTO evidence VALUES(?)',(json.dumps({'nested':{'storage_evidence_key':'private/catalog/evidence/pinned.json.gz'}}),))
    now=datetime(2026,12,1,tzinfo=timezone.utc)
    client=Mock()
    def obj(key, age):return {'Key':key,'Size':100,'LastModified':now-timedelta(days=age)}
    client.list_objects_v2.return_value={'Contents':[
        obj('private/catalog/evidence/pinned.json.gz',30),
        obj('private/catalog/evidence/garbage.json.gz',30),
        obj('private/catalog/evidence/young.json.gz',1),
        obj('private/customer-documents/cv.pdf',30)]}
    client.delete_objects.return_value={}
    cursor=tmp_path/'cursor.json'
    result=collect_evidence_garbage(path,client,'bucket',apply=True,now=now,cursor_path=cursor)
    assert result['deleted_objects']==0
    # A missed device transfer leaves an older database generation pinned.
    held=collect_evidence_garbage(path,client,'bucket',apply=True,now=now+timedelta(days=8),
        cursor_path=cursor,recovery_floor=(now-timedelta(days=1)).timestamp())
    assert held['deleted_objects']==0
    result=collect_evidence_garbage(path,client,'bucket',apply=True,now=now+timedelta(days=8),cursor_path=cursor,recovery_floor=(now+timedelta(hours=1)).timestamp())
    assert result['deleted_objects']==1
    assert client.delete_objects.call_args.kwargs['Delete']['Objects']==[{'Key':'private/catalog/evidence/garbage.json.gz'}]


def test_gc_does_not_advance_cursor_after_failed_delete(tmp_path):
    path=tmp_path/'gc.db';sqlite3.connect(path).close()
    client=Mock();client.list_objects_v2.return_value={'Contents':[{
        'Key':'private/catalog/evidence/old.json.gz','Size':10,
        'LastModified':datetime(2020,1,1,tzinfo=timezone.utc)}],
        'IsTruncated':True,'NextContinuationToken':'next'}
    client.delete_objects.return_value={'Errors':[{'Code':'failure'}]}
    cursor=tmp_path/'cursor.json'
    collect_evidence_garbage(path,client,'bucket',apply=True,cursor_path=cursor,now=datetime(2026,11,1,tzinfo=timezone.utc),max_seconds=0.001)
    # Simulate a later pass over the same page after the orphan grace period.
    cursor.unlink(missing_ok=True)
    with pytest.raises(RuntimeError):collect_evidence_garbage(path,client,'bucket',apply=True,cursor_path=cursor)
    assert not cursor.exists()


def test_version_retention_keeps_current_previous_and_owner_json_reference(tmp_path,monkeypatch):
    store=_store(tmp_path,monkeypatch)
    for number in range(4):
        snapshot=_snapshot(str(number))
        snapshot['observed_at']=f'2026-10-0{number+1}T12:00:00+00:00'
        snapshot['jobs'][0]['description']=snapshot['jobs'][0]['description_text']=f'Meaningful duties {number}'
        store.ingest_snapshots_bulk([snapshot])
    with sqlite3.connect(tmp_path/'catalog.db') as db:
        versions=[r[0] for r in db.execute('SELECT version_id FROM job_posting_versions ORDER BY version_number')]
        db.execute('CREATE TABLE owner_reference(payload_json TEXT)')
        db.execute('INSERT INTO owner_reference VALUES(?)',(json.dumps({'job_version_id':versions[0]}),))
    result=prune_versions(tmp_path/'catalog.db',apply=True,now=datetime(2026,12,1,tzinfo=timezone.utc))
    assert result['deleted_versions']==1
    with sqlite3.connect(tmp_path/'catalog.db') as db:
        assert {r[0] for r in db.execute('SELECT version_id FROM job_posting_versions')}=={versions[0],versions[2],versions[3]}


def test_old_terminal_cycle_diagnostics_expire_without_touching_live_cycle(tmp_path,monkeypatch):
    _store(tmp_path,monkeypatch)
    path=tmp_path/'catalog.db'
    with sqlite3.connect(path) as db:
        for name,status in [('done','completed'),('live','running')]:
            db.execute('''INSERT INTO acquisition_cycles(cycle_id,window_key,status,scheduled_at,created_at,updated_at)
                VALUES(?,?,?,'2026-01-01','2026-01-01','2026-01-01')''',(name,name,status))
    result=prune_cycle_history(path,apply=True,now=datetime(2026,12,1,tzinfo=timezone.utc))
    assert result['deleted_cycles']==1
    with sqlite3.connect(path) as db:assert db.execute('SELECT cycle_id FROM acquisition_cycles').fetchone()[0]=='live'


def test_unchanged_job_remains_a_candidate_in_later_publication_cycle(tmp_path,monkeypatch):
    store=_store(tmp_path,monkeypatch)
    store.ingest_snapshots_bulk([_snapshot('first')])
    second=_snapshot('second');second['observed_at']='2026-10-08T13:00:00+00:00'
    store.ingest_snapshots_bulk([second])
    monkeypatch.setattr(store,'_publication_rows_with_completeness',lambda rows,**kwargs:([dict(r) for r in rows],[]))
    snapshot,rejected=store._prepare_publication_snapshot(cycle_id='second',
        target_scope='o.target_id=?',target_scope_params=(second['target_id'],),policy=None,include_previous=False)
    assert len(snapshot)==1 and not rejected


def test_registry_rounds_keep_running_work_and_compact_completed_totals(tmp_path):
    from backend.acquisition.employer_rounds import initialize,next_batch,summary
    with sqlite3.connect(tmp_path/'rounds.db') as db:
        db.row_factory=sqlite3.Row;initialize(db)
        for number in range(1,5):
            db.execute('INSERT INTO employer_collection_rounds VALUES(?,?,?,1)',
                (number,'2026-01-01T00:00:00+00:00',None if number==4 else '2026-01-02T00:00:00+00:00'))
            db.execute('INSERT INTO employer_collection_round_members(round_id,source_key,source_json) VALUES(?,?,?)',
                (number,'source','{"source_key":"source"}'))
        round_id,members=next_batch(db,1)
        assert round_id==4 and [m['source_key'] for m in members]==['source']
        assert members[0]['claim'] and members[0]['claim_started']
        assert [r[0] for r in db.execute('SELECT round_id FROM employer_collection_rounds ORDER BY round_id')]==[3,4]
        assert summary(db)['rounds_completed']==3


def test_evidence_gc_resolves_escaped_paths_and_history(tmp_path):
    from backend.acquisition.catalog_storage_policy import referenced_evidence
    with sqlite3.connect(tmp_path/'nested.db') as db:
        db.execute('CREATE TABLE application_job_snapshots(details TEXT)')
        db.execute('CREATE TABLE work(payload_json TEXT)')
        first,second=['private/catalog/evidence/'+n+'.json.gz' for n in ('history','pending')]
        db.execute('INSERT INTO application_job_snapshots VALUES(?)',(json.dumps({'detail':first}),))
        db.execute('INSERT INTO work VALUES(?)',(json.dumps({'keys':[second]}).replace('/',chr(92)+'/'),))
        assert referenced_evidence(db)=={first,second}


def test_slow_reference_scan_commits_only_one_bounded_batch_and_resumes(tmp_path, monkeypatch):
    from backend.acquisition import catalog_storage_policy as policy
    store = _store(tmp_path, monkeypatch)
    store.ingest_snapshots_bulk([_snapshot()])
    path = tmp_path / 'catalog.db'
    with sqlite3.connect(path) as db:
        fields = [r[1] for r in db.execute('PRAGMA table_info(job_source_observations)')]
        current = dict(zip(fields, db.execute('SELECT * FROM job_source_observations').fetchone()))
        for i in range(3):
            old = dict(current, observation_id=f'old-{i}', cycle_id=f'cycle-{i}',
                       observed_at='2026-09-01T00:00:00+00:00')
            db.execute('INSERT INTO job_source_observations VALUES ('+','.join('?' for _ in fields)+')',
                       tuple(old[k] for k in fields))
    clock = Mock()
    clock.monotonic.side_effect = [0, 130, 270, 271, 300, 301, 450]
    monkeypatch.setattr(policy, 'time', clock)
    args = dict(apply=True, now=datetime(2026,12,1,tzinfo=timezone.utc), max_seconds=120, batch_size=2)
    first = prune_observations(path, **args)
    assert first['lock_wait_seconds'] == 130 and first['scan_seconds'] == 140
    assert first['deleted_observations'] == 2 and first['stopped'] == 'time_slice'
    second = prune_observations(path, **args)
    assert second['complete'] and second['deleted_observations'] == 1
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT observation_id FROM job_source_observations').fetchall() == [(current['observation_id'],)]
