from backend.acquisition.employer_focus import SCOPE_VERSION
from backend.repositories.sqlite_acquisition import SqliteAcquisitionStore
from tests.test_publication_recovery import ingest
from tests import test_jobs_role_scoped_feed as roles
from tests.test_rc010_first_acquisition_slice import ApiRouteContext, _UserHandler, build_route_registry


def test_optional_summary_does_not_override_source_gates(tmp_path, monkeypatch):
    store = SqliteAcquisitionStore(tmp_path/'catalog.db')
    job = dict(job_id='job',title='Business Development Analyst',company='Employer',
        location='Berlin',country='DE',is_listed=True,url='https://employer.example/jobs/1',
        employer_focus={'scope_version':SCOPE_VERSION},
        description='Responsibilities and qualifications for this commercial position. '*3)
    ingest(store,jobs=[job]+[dict(job,job_id=str(i),url=f'https://employer.example/jobs/{i}',**attrs)
        for i,attrs in enumerate([{'title':'Working Student Business Analyst'},
            {'country':'FR'}, {'is_listed':False}, {'title':'Forklift Driver'},
            {'description':'We require at least 5 years of experience in business development. '*3}],2)])
    monkeypatch.setenv('RUNR_EMPLOYER_FOCUS_ONLY','1')
    monkeypatch.setenv('RUNR_SOURCE_PUBLICATION','1')
    result=store.publish_pending_catalog_jobs(batch_size=10)
    assert result['published']==1
    with store._connect() as conn:
        assert conn.execute('select title from canonical_jobs join acquisition_publication_jobs using(canonical_job_id)').fetchall()[0][0]==job['title']
        assert not conn.execute('select 1 from job_description_intelligence').fetchone()
    assert store.publish_pending_catalog_jobs()['processed']==0


def test_explicit_browse_includes_unclassified_jobs_without_changing_saved_roles(request):
    fixture=roles.RoleScopedFeedTests()
    request.addfinalizer(fixture.doCleanups)
    app=fixture.classified()
    with app.repositories.personalized_jobs_store._connect() as db:
        db.execute('DELETE FROM job_filter_intelligence')
        db.commit()
    handler=_UserHandler('user-a')
    context=ApiRouteContext(application=app,handler=handler,method='GET',segments=('personalized-jobs',),
                            query={'browse_all':['true'],'view':['cards']})
    assert build_route_registry().dispatch(context,auth_required=True)
    assert handler.payload[0]==200
    assert len(handler.payload[1]['jobs'])>=2
    assert app.get_personalized_jobs('user-a',require_role_selection=True)['selection_required']
