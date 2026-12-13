"""End processes without exception handlers or context manager cleanup."""
import json
import sqlite3
import subprocess
import sys

import pytest
from backend.acquisition.employer_focus import SCOPE_VERSION
from backend.acquisition.employer_rounds import next_batch, stage_import, drain_import, summary
from backend.repositories.sqlite_acquisition import SqliteAcquisitionStore
from scripts.priority_employer_collection import connect, record_success

CRASH = """
import os,sqlite3,sys,runpy
mode=sys.argv.pop(1)
original=sqlite3.connect
def connect(*args,**kwargs):
    db=original(*args,**kwargs)
    def trace(sql):
        if mode=='mid_write' and 'insert' in sql.lower() and 'into job_posting_versions' in sql.lower():
            os._exit(82)
    db.set_trace_callback(trace)
    return db
sqlite3.connect=connect
if mode=='pre_commit':os._exit(81)
runpy.run_path('scripts/import_employer_focus.py',run_name='__main__')
os._exit(83)
"""


@pytest.mark.parametrize('mode,code',[('pre_commit',81),('mid_write',82),('post_commit',83)])
def test_process_loss_replays_one_import(tmp_path,mode,code,monkeypatch):
    monkeypatch.setenv('RUNR_CATALOG_MAINTENANCE_LOCK',str(tmp_path/'catalog.lock'))
    registry=tmp_path/'registry.db'
    catalog=tmp_path/'app.db'
    SqliteAcquisitionStore(catalog)
    job=dict(job_id='job',rank='1',career_url='https://employer.example/jobs',
        company_website='https://employer.example',title='Business Development Analyst',
        company_name='Employer',location='Berlin',country='DE',source_ats='ashby',
        is_listed=True,url='https://employer.example/jobs/1',
        employer_focus={'scope_version':SCOPE_VERSION},
        description='Responsibilities and qualifications for this commercial position. '*3)
    db=connect(registry)
    record_success(db,job,jobs=1,method='feed',coverage='complete',evidence='receipt',at='2026-11-13T12:00:00+00:00')
    rid,(owner,)=next_batch(db,1)
    stage_import(db,rid,owner,json.dumps(job).encode(),usable=1,focused=1,outcome='complete',duration=2)
    args=['--input','-','--observed-at',owner['claim_started'],'--db',str(catalog)]
    def die(payload,stamp):
        assert stamp==owner['claim_started']
        subprocess.run([sys.executable,'-c',CRASH,mode,*args],input=payload,check=True,timeout=45)
    with pytest.raises(subprocess.CalledProcessError) as caught:
        drain_import(db,die)
    assert caught.value.returncode==code
    db.close()
    with sqlite3.connect(catalog) as c:
        assert c.execute('pragma integrity_check').fetchone()==('ok',)
        assert c.execute('select count(*) from job_posting_versions').fetchone()[0]==int(mode=='post_commit')
    with connect(registry) as db:
        assert db.execute('select count(*) from employer_outbox').fetchone()[0]==1
        def retry(payload,stamp):
            subprocess.run([sys.executable,'scripts/import_employer_focus.py',*args],
                           input=payload,check=True,timeout=45)
        drain_import(db,retry)
        assert summary(db)['states']=={'completed':1}
        assert db.execute('select count(*) from employer_outbox').fetchone()[0]==0
    with sqlite3.connect(catalog) as c:
        for table in ['job_posting_versions','job_source_observations','job_enrichment_queue']:
            assert c.execute('select count(*) from '+table).fetchone()[0]==1
        assert c.execute('pragma foreign_key_check').fetchone() is None
        assert c.execute('SELECT jobs_observed FROM acquisition_cycles').fetchone()==(1,)
        assert c.execute('SELECT valid_snapshot,complete_snapshot,jobs_observed FROM acquisition_tasks').fetchone()==(1,0,1)
