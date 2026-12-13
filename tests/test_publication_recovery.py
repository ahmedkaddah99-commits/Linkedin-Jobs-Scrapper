import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.repositories.sqlite_acquisition import SqliteAcquisitionStore
from backend.database.connection import is_transient_database_error


def ingest(store, cycle='failed-old-cycle', jobs=None, observed=None):
    store.ensure_targets([{
        'target_id':'producer-fixture','target_kind':'employer_career_site',
        'display_name':'Employer','canonical_target_url':'https://employer.example',
        'provenance_url':'https://employer.example','request_url':'https://employer.example/jobs',
        'connector':'fixture','enabled':True,'publication_enabled':True,'config':{},
    }])
    return store.ingest_snapshots_bulk([{
        'cycle_id':cycle,'task_id':'task-'+cycle,'target_id':'producer-fixture',
        'observed_at':observed or (datetime.now(timezone.utc)-timedelta(days=1)).isoformat(),'complete_snapshot':True,
        'valid_snapshot':True,'closure_safe':False,
        'jobs':jobs or [{'job_id':'job','title':'Business Development Associate','company':'Employer',
                        'location':'Berlin','url':'https://employer.example/jobs/1',
                        'description':'Responsibilities and qualifications for this engineering position. '*3}],
    }])


def test_recovers_jobs_from_old_failed_cycles_without_source_replay(tmp_path):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db')
    ingest(store)
    result=store.publish_pending_catalog_jobs(batch_size=10)
    assert result['published']==1
    with store._connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM acquisition_publication_jobs').fetchone()[0]==1
        assert conn.execute("SELECT status FROM acquisition_publication_queue").fetchone()[0]=='published'
    assert store.publish_pending_catalog_jobs(batch_size=10)['published']==0


def test_recovery_survives_commit_failure_and_preserves_existing_feed(tmp_path,monkeypatch):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db')
    ingest(store)
    first=store.publish_pending_catalog_jobs(batch_size=1)
    ingest(store,cycle='second',jobs=[{'job_id':'job-2','title':'Business Development Analyst','company':'Employer',
            'url':'https://employer.example/jobs/2','location':'Berlin','description':'A detailed engineering role. '*8}])
    original=store._record_publication_audit
    def fail(*args,**kwargs):raise RuntimeError('interrupted')
    monkeypatch.setattr(store,'_record_publication_audit',fail)
    with pytest.raises(RuntimeError,match='interrupted'):
        store.publish_pending_catalog_jobs(batch_size=1)
    with store._connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM acquisition_publication_jobs').fetchone()[0]==1
        assert conn.execute("SELECT COUNT(*) FROM acquisition_publication_queue WHERE status='pending'").fetchone()[0]==1
    monkeypatch.setattr(store,'_record_publication_audit',original)
    assert store.publish_pending_catalog_jobs(batch_size=1)['published']==1
    with store._connect() as conn:
        head=conn.execute('SELECT publication_id FROM acquisition_publication_head WHERE head_id=1').fetchone()[0]
        assert head==first['publication_id']
        assert conn.execute('SELECT COUNT(*) FROM acquisition_publication_jobs WHERE publication_id=?',(head,)).fetchone()[0]==2
        snapshot=json.loads(conn.execute('SELECT snapshot_json FROM acquisition_publications WHERE publication_id=?',(head,)).fetchone()[0])
        assert len(snapshot)==2


def test_navigation_page_is_explicitly_rejected_even_under_v1(tmp_path):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db')
    ingest(store,jobs=[{'job_id':'navigation','title':'Privacy policy','company':'Employer',
                       'url':'https://employer.example/privacy','source_ats':'generic_employer_site'}])
    result=store.publish_pending_catalog_jobs(batch_size=10)
    assert result['published']==0
    assert result['rejected']==1
    with store._connect() as conn:
        row=conn.execute('SELECT status,reason_codes_json FROM acquisition_publication_queue').fetchone()
        assert row['status']=='rejected'
        assert 'owner_role_policy_excluded' in json.loads(row['reason_codes_json'])


def test_hrana_connection_close_is_retryable():
    assert is_transient_database_error(ValueError('Hrana: `http error: `connection closed before message completed``'))


def test_empty_task_completion_uses_bounded_set_updates(tmp_path,monkeypatch):
    from scripts.publish_producer_states import _bulk_complete_empty_tasks
    store=SqliteAcquisitionStore(tmp_path/'catalog.db')
    with store._connect() as conn:
        conn.execute("INSERT INTO acquisition_tasks(task_id,cycle_id,target_id,status,created_at,updated_at) VALUES('empty','cycle','target','pending','before','before')")
    original=store._run_transaction
    class NoPerRow:
        def __init__(self,conn):self.conn=conn
        def execute(self,*args):return self.conn.execute(*args)
        def executemany(self,*args):raise AssertionError('One remote statement per task')
    monkeypatch.setattr(store,'_run_transaction',lambda fn:original(lambda conn:fn(NoPerRow(conn))))
    _bulk_complete_empty_tasks(store,[('empty',True,False,'partial')])
    with store._connect() as conn:
        row=conn.execute("SELECT status,valid_snapshot FROM acquisition_tasks WHERE task_id='empty'").fetchone()
        assert row['status']=='partial' and row['valid_snapshot']==1


def test_collector_round_changes_do_not_abandon_capped_delivery_cycle(tmp_path,monkeypatch):
    from tests.test_producer_state_delivery import _manifest,_seed_producer_states
    import scripts.publish_producer_states as publisher
    manifest=_manifest(tmp_path)
    linkedin,employer=_seed_producer_states(tmp_path,employer_title="Business Development Analyst")
    args=dict(manifest_path=manifest,linkedin_state=linkedin,employer_state=employer,
              data_dir=tmp_path/'backend',source_version='same-release')
    first=publisher.run_delivery(**args,controls=publisher.BackfillControls(batch_size=250,max_companies=1))
    assert first['status']=='stopped'
    monkeypatch.setattr(publisher,'_linkedin_run_marker',lambda _: 'new-collector-round')
    monkeypatch.setattr(publisher,'_employer_run_marker',lambda _: 'another-new-round')
    second=publisher.run_delivery(**args,controls=publisher.BackfillControls(batch_size=250,max_companies=50))
    assert second['cycle_id']==first['cycle_id']
    assert second['status'] in ('completed','degraded')


def test_recovery_fences_a_version_changed_after_gate_evaluation(tmp_path,monkeypatch):
    from backend.acquisition.publication import StalePublicationHeadError
    store=SqliteAcquisitionStore(tmp_path/'catalog.db');ingest(store)
    original=store._publication_rows_with_completeness
    def concurrent_change(*args,**kwargs):
        result=original(*args,**kwargs)
        with store._connect() as conn:
            conn.execute("UPDATE canonical_jobs SET current_version_id='new-version'")
        return result
    monkeypatch.setattr(store,'_publication_rows_with_completeness',concurrent_change)
    with pytest.raises(StalePublicationHeadError,match='Job changed'):
        store.publish_pending_catalog_jobs(batch_size=10)
    with store._connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM acquisition_publication_jobs').fetchone()[0]==0
        assert conn.execute('SELECT status FROM acquisition_publication_queue').fetchone()[0]=='pending'


def test_rejected_job_requeues_after_content_changes(tmp_path):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db')
    ingest(store,jobs=[{'job_id':'job','title':'Privacy policy','company':'Employer','url':'https://employer.example/privacy'}])
    assert store.publish_pending_catalog_jobs(batch_size=10)['rejected']==1
    with store._connect() as conn:
        conn.execute("UPDATE canonical_jobs SET title='Business Development Associate',last_seen_at='2026-10-09T12:00:00Z'")
        assert conn.execute('SELECT status FROM acquisition_publication_queue').fetchone()[0]=='pending'


def test_recovery_policy_cannot_silently_downgrade_published_policy(tmp_path):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db');ingest(store)
    store.publish_pending_catalog_jobs(batch_size=10)
    with pytest.raises(ValueError,match='policy'):
        store.publish_pending_catalog_jobs(batch_size=10,policy_version='publication_policy_v2')


def test_active_job_removed_by_head_change_is_requeued(tmp_path):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db');ingest(store)
    first=store.publish_pending_catalog_jobs(batch_size=10)
    with store._connect() as conn:
        conn.execute("""INSERT INTO acquisition_publications(publication_id,cycle_id,status,snapshot_json,published_at,
            valid_until,previous_publication_id,origin,created_by,scheduled_run_id,preflight_json,policy_version)
            VALUES('replacement','replacement','valid','[]','now','','','system','test','','{}','publication_policy_v1')""")
        conn.execute("UPDATE acquisition_publication_head SET publication_id='replacement',updated_at='later' WHERE head_id=1")
        assert conn.execute('SELECT status FROM acquisition_publication_queue').fetchone()[0]=='pending'
    assert store.publish_pending_catalog_jobs(batch_size=10)['published']==1


def test_recovery_transaction_does_not_stream_candidate_rows(tmp_path,monkeypatch):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db')
    ingest(store,jobs=[{'job_id':str(i),'title':'Business Development Associate','company':'Employer',
        'url':f'https://employer.example/jobs/{i}','description':'Engineering responsibilities. '*8}
        for i in range(3)])
    original=store._run_transaction
    class BoundedRead:
        def __init__(self,conn):self.conn=conn
        def execute(self,sql,*args):
            cursor=self.conn.execute(sql,*args)
            if sql.lstrip().upper().startswith(('SELECT','WITH')) and cursor.description:
                rows=cursor.fetchall()
                assert len(rows)<=1,'A recovery transaction must not stream candidates over remote cursors'
                class Row:
                    def fetchone(self):return rows[0] if rows else None
                    def fetchall(self):return rows
                return Row()
            return cursor
    monkeypatch.setattr(store,'_run_transaction',lambda fn:original(lambda conn:fn(BoundedRead(conn))))
    assert store.publish_pending_catalog_jobs(batch_size=3)['published']==3


def test_recovery_fences_run_under_a_write_transaction(tmp_path,monkeypatch):
    store=SqliteAcquisitionStore(tmp_path/'catalog.db');ingest(store)
    original=store._run_transaction
    class AtomicFence:
        def __init__(self,conn):self.conn=conn
        def execute(self,sql,*args):
            if sql.lstrip().upper().startswith('SELECT'):
                assert self.conn._connection.in_transaction,'Fences must run after acquiring the write transaction'
            return self.conn.execute(sql,*args)
    monkeypatch.setattr(store,'_run_transaction',lambda fn:original(lambda conn:fn(AtomicFence(conn))))
    assert store.publish_pending_catalog_jobs(batch_size=1)['published']==1


def test_http_batch_preserves_atomic_outcomes_and_rejects_stale_inputs(tmp_path,monkeypatch):
    import backend.database.http_batch as batches
    store=SqliteAcquisitionStore(tmp_path/'catalog.db');ingest(store)
    monkeypatch.setenv('RUNR_PUBLICATION_RECOVERY_HTTP_BATCH','1')
    def execute(statements):
        def write(conn):
            conn.execute('BEGIN IMMEDIATE')
            for sql,args in statements:conn.execute(sql,args)
        store._run_transaction(write)
    monkeypatch.setattr(batches,'execute_atomic_batch',execute)
    assert store.publish_pending_catalog_jobs(batch_size=10)['published']==1
    assert store.publish_pending_catalog_jobs(batch_size=10)['processed']==0
    ingest(store,cycle='next',jobs=[{'job_id':'second','title':'Business Development Associate','company':'Employer',
        'url':'https://employer.example/jobs/second','description':'Engineering responsibilities. '*8}])
    def stale(statements):
        with store._connect() as conn:
            conn.execute("UPDATE acquisition_publication_queue SET revision=revision+1 WHERE status='pending'")
        execute(statements)
    monkeypatch.setattr(batches,'execute_atomic_batch',stale)
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):store.publish_pending_catalog_jobs(batch_size=10)
    with store._connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM acquisition_publication_jobs').fetchone()[0]==1


def test_publication_edits_hidden_replay_closure_reopening(tmp_path):
    import sqlite3
    from backend.repositories.catalog_publication_recovery import apply_availability
    path = tmp_path / 'catalog.db'
    store = SqliteAcquisitionStore(path)
    stamp = datetime.now(timezone.utc) - timedelta(hours=1)
    def at(n):
        return (stamp + timedelta(seconds=n)).isoformat()

    def poll(n, flag, title='Business Development Associate'):
        job = {'job_id':'job','title':title,'company':'Employer','location':'Berlin',
               'source_ats':'ashby','is_listed':flag,'url':'https://employer.example/jobs/1',
               'description':'Responsibilities and qualifications for this business position. '*3}
        ingest(store,cycle=f'poll-{n}',jobs=[job],observed=at(n))
        store.publish_pending_catalog_jobs(batch_size=10)

    def members():
        with store._connect() as conn:
            rows = json.loads(conn.execute("SELECT snapshot_json FROM acquisition_publications").fetchone()[0])
            assert len(rows) == conn.execute("SELECT count(*) FROM acquisition_publication_jobs").fetchone()[0]
            return rows

    poll(1, True)
    assert len(members()) == 1
    poll(2, True, 'Business Development Analyst')
    assert members()[0]['title']=='Business Development Analyst'
    poll(3, False)
    assert members() == []
    poll(4, None)
    assert members() == []
    poll(6, True)
    assert members()[0]['title']=='Business Development Associate'
    poll(5, False)
    assert len(members()) == 1
    with sqlite3.connect(path) as conn:
        key,version=conn.execute('SELECT canonical_job_id,current_version_id FROM canonical_jobs').fetchone()
        result=dict(canonical_job_id=key, state='deleted', url='https://employer.example/jobs/1',
                    reason='http_gone', missing_checks=2)
        assert apply_availability(conn,result,expected_version=version,observed_at=at(8))
        assert not apply_availability(conn,dict(result,state='active'),expected_version=version,observed_at=at(7))
    assert members() == []
    poll(7, True)
    assert members() == []
    poll(9, True)
    assert len(members()) == 1
