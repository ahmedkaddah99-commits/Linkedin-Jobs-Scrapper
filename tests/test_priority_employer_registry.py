from scripts.priority_employer_collection import connect,record_success


def test_verified_source_page_allowance_survives_round_snapshot(tmp_path):
    from scripts.priority_employer_collection import prepare_source
    from backend.acquisition.employer_rounds import next_batch
    db=connect(tmp_path/'registry.sqlite3')
    source={'rank':'12','company_name':'Siemens AG','career_url':'https://jobs.siemens.com/search/?country=Germany',
            '_max_pages':160,'_business_candidates_only':False}
    record_success(db,source,jobs=41,method='html',coverage='partial',evidence='receipt',at='2026-11-14T12:00:00+00:00')
    _,members=next_batch(db,1)
    row=prepare_source(members[0],{})
    assert row['_max_pages']==160
    assert row['_business_candidates_only'] is True
    assert row['career_url']==source['career_url']


def test_source_page_allowances_keep_default_and_upper_bound():
    import json
    from scripts.priority_employer_collection import prepare_source
    source={'rank':'1','company_name':'Employer','career_url':'https://example.org/jobs'}
    assert prepare_source(source,{})['_max_pages']==100
    assert prepare_source({**source,'source_json':json.dumps({'_max_pages':9999})},{})['_max_pages']==200


def test_registry_grows_only_from_usable_yield_and_updates_same_source(tmp_path):
    db=connect(tmp_path/'registry.sqlite3')
    row={'rank':'8','company_name':'Employer','career_url':'https://employer.example/jobs'}
    args=dict(method='public_feed',coverage='partial',evidence='receipt.json',at='2026-11-13T12:00:00+00:00')
    record_success(db,row,jobs=0,**args)
    assert db.execute('SELECT count(*) FROM priority_employers').fetchone()[0]==0
    record_success(db,row,jobs=3,**args)
    record_success(db,row,jobs=5,**args)
    records=db.execute('SELECT * FROM priority_employers').fetchall()
    assert len(records)==1
    assert records[0]['usable_jobs']==5
    assert records[0]['coverage']=='partial'
    assert records[0]['next_due_at']=='2026-11-13T12:00:00+00:00'


def test_full_round_resumes_before_repeating_any_employer(tmp_path):
    from backend.acquisition.employer_rounds import next_batch,finish_member,summary
    db=connect(tmp_path/'registry.sqlite3')
    for i in range(3):
        record_success(db,{'rank':str(i),'company_name':str(i),'career_url':f'https://example.org/{i}'},jobs=1,method='feed',coverage='complete',evidence='receipt',at='2026-11-13T12:00:00+00:00')
    round_id,first=next_batch(db,2)
    finish_member(db,round_id,first[0]['source_key'],claim=first[0]['claim'],usable=3,outcome='complete')
    resumed,second=next_batch(db,2)
    assert resumed==round_id
    assert first[0]['source_key'] not in {s['source_key'] for s in second}
    for s in second:
        finish_member(db,round_id,s['source_key'],claim=s['claim'],outcome='failed',failed=True)
    assert summary(db)['rounds_completed']==1
    new_round,sources=next_batch(db,3)
    assert new_round!=round_id and len(sources)==3


def test_stale_completion_and_recovery_of_unacknowledged_import(tmp_path):
    import pytest
    from backend.acquisition.employer_rounds import next_batch, finish_member, stage_import, drain_import, summary
    path = tmp_path/'registry.sqlite3'
    db = connect(path)
    record_success(db,{'rank':'1','company_name':'A','career_url':'https://example.org/a'},
                   jobs=1,method='feed',coverage='complete',evidence='receipt',at='2026-11-13T12:00:00+00:00')
    round_id, (old,) = next_batch(db, 1)
    _, (new,) = next_batch(db, 1)
    with pytest.raises(RuntimeError, match='stale_employer_claim'):
        finish_member(db,round_id,old['source_key'],claim=old['claim'])
    stage_import(db,round_id,new,b'payload',usable=1,focused=1,outcome='complete',duration=2)
    with pytest.raises(RuntimeError, match='pending_import'):
        next_batch(db, 1)
    committed = set()
    def interrupted(payload, timestamp):
        committed.add((payload, timestamp))
        raise RuntimeError('interrupted after commit')
    with pytest.raises(RuntimeError,match='interrupted'):
        drain_import(db, interrupted)
    db.close()
    with connect(path) as db:
        drain_import(db, lambda payload, stamp: committed.add((payload, stamp)))
        drain_import(db, lambda *_: pytest.fail('already acknowledged'))
        assert committed == {(b'payload',new['claim_started'])}
        assert summary(db)['states']=={'completed':1}
        assert summary(db)['rounds_completed']==1


def test_ready_registry_result_does_not_wait_for_slow_first_source(tmp_path,monkeypatch):
    from scripts import priority_employer_collection as run
    from threading import Event
    import sys
    path=tmp_path/'registry.sqlite3'
    with connect(path) as db:
        for i in range(2):
            record_success(db,{'rank':str(i),'company_name':str(i),'career_url':f'https://example.org/{i}'},
                           jobs=1,method='feed',coverage='complete',evidence='receipt',at='2026-11-13T12:00:00+00:00')
        first=db.execute('SELECT rank FROM priority_employers ORDER BY source_key LIMIT 1').fetchone()[0]
    released = Event()
    timed_out = []
    def collect(row,*args,**kwargs):
        if row['rank']==first and not released.wait(3):
            timed_out.append(first)
        return {'status':'partial'},[dict(job_detail_url='https://example.org/job',description='example '*20,country='FR')]
    original=run.record_success
    def record(db,row,**kwargs):
        original(db,row,**kwargs)
        if row['rank']!=first:
            released.set()
    monkeypatch.setattr(run,'record_success',record)
    monkeypatch.setattr(run.m,'collect',collect)
    inventory=tmp_path/'inventory.csv'
    inventory.write_text('rank\n')
    monkeypatch.setattr(sys,'argv',['collect','run','--registry',str(path),'--inventory',str(inventory),
        '--output',str(tmp_path/'output'),'--db',str(tmp_path/'catalog.db'),'--retain-response-cache'])
    run.main()
    assert released.is_set() and not timed_out
    import json
    batch=json.loads((tmp_path/'priority-transport.json').read_text())
    assert batch['attempted']==2 and batch['requests']==0 and batch['ready_lag']>=0


def test_real_import_replay_after_commit_before_ack(tmp_path):
    import json
    from datetime import datetime, timezone
    import sqlite3
    import subprocess
    import sys
    from backend.acquisition.employer_focus import SCOPE_VERSION
    from backend.repositories.sqlite_acquisition import SqliteAcquisitionStore

    path = tmp_path / 'catalog.db'
    SqliteAcquisitionStore(path)
    observed = datetime.now(timezone.utc).isoformat()
    job = dict(job_id='job', rank='1', career_url='https://employer.example/jobs',
               company_website='https://employer.example', title='Business Development Analyst',
               company_name='Employer', location='Berlin', country='DE', source_ats='ashby',
               is_listed=True, url='https://employer.example/jobs/1',
               employer_focus={'scope_version':SCOPE_VERSION},
               description='Responsibilities and qualifications for this commercial position. '*3)
    args = [sys.executable, 'scripts/import_employer_focus.py', '--input', '-',
            '--observed-at', observed, '--db', str(path)]
    for status in ('staged_for_enrichment', 'already_imported'):
        process = subprocess.run(args, input=json.dumps(job).encode(), check=True,
                                 capture_output=True, timeout=60)
        assert json.loads(process.stdout.splitlines()[-1])['status'] == status
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT count(*) FROM job_posting_versions').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM job_enrichment_queue').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM acquisition_publication_jobs').fetchone()[0] == 0
        assert db.execute('SELECT jobs_observed,jobs_new FROM acquisition_cycles').fetchone()==(1,1)
    jobs = [dict(job,job_id=str(i),url=f'https://employer.example/jobs/{i}',
                 title=f'Business Development Analyst {i}') for i in range(22)]
    payload = b'\n'.join(json.dumps(row).encode() for row in [jobs[0],*jobs])
    subprocess.run(args,input=payload,check=True,capture_output=True,timeout=60)
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT jobs_observed,jobs_duplicates FROM acquisition_cycles WHERE jobs_observed>1').fetchone()==(22,1)
        # Reproduce a pending lease with chunks present but no cycle completion.
        db.execute("""UPDATE acquisition_cycles SET status='running',lease_owner='employer-focus',
            lease_token='fixture',lease_expires_at='2099-01-01T00:00:00+00:00',jobs_observed=0
            WHERE jobs_observed=22""")
    subprocess.run(args,input=payload,check=True,capture_output=True,timeout=60)
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT jobs_observed,jobs_new FROM acquisition_cycles WHERE jobs_observed>1').fetchone()==(22,0)


def test_interrupted_source_gets_one_slot_alongside_fresh_work(tmp_path):
    from backend.acquisition.employer_rounds import next_batch
    db=connect(tmp_path/'registry.sqlite3')
    for i in range(9):
        record_success(db,{'rank':str(i),'company_name':str(i),'career_url':f'https://example.org/{i}'},
                       jobs=1,method='feed',coverage='complete',evidence='receipt',at='2026-11-13T12:00:00+00:00')
    _,first=next_batch(db,3)
    _,second=next_batch(db,3)
    _,third=next_batch(db,3)
    old={s['source_key'] for s in first}
    assert [s['source_key'] for s in second if s['source_key'] in old]==[first[0]['source_key']]
    assert second[0]['claim']!=first[0]['claim']
    assert third[0]['source_key']==first[1]['source_key']
    assert len({s['source_key'] for s in first+second+third})==7


def test_every_employer_gets_a_first_slot_across_rounds(tmp_path):
    from backend.acquisition.employer_rounds import next_batch, finish_member
    db=connect(tmp_path/'registry.sqlite3')
    for i in range(10):
        record_success(db,{'rank':str(i),'company_name':str(i),'career_url':f'https://example.org/{i}'},
                       jobs=1,method='feed',coverage='complete',evidence='receipt',at='2026-11-13T12:00:00+00:00')
    first=set()
    for _ in range(5):
        for _ in range(2):
            rid, batch = next_batch(db, 5)
            first.add(batch[0]['rank'])
            for item in batch:
                finish_member(db,rid,item['source_key'],claim=item['claim'],outcome='partial')
    assert len(first)==10
