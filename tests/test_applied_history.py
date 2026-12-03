from types import SimpleNamespace
from backend.profiles.applied_history import application_records


def test_catalog_applications_keep_stable_ids_and_saved_status_or_deletion():
    job = {'title':'Analyst','company':{'name':'Example'},'location':'Berlin'}
    store = SimpleNamespace(list_dispositions=lambda uid, states: {'job-1':{'applied_at':'2026-12-03T10:00:00Z'}})
    app = SimpleNamespace(repositories=SimpleNamespace(personalized_jobs_store=store), get_personalized_job_detail=lambda uid, jid:job)
    user = SimpleNamespace(user_id='owner')
    row = application_records(app,user,[])[0]
    assert row['tracker_status'] == 'applied' and row['company'] == 'Example'
    assert row['job_workspace_url'] == '/jobs/job-1'
    assert application_records(app,user,[])[0]['review_id'] == row['review_id']
    saved = {**row,'tracker_status':'offer','applied_history_hidden':True}
    assert application_records(app,user,[saved]) == [saved]
    assert application_records(app,SimpleNamespace(user_id='other'),[])[0]['review_id'] != row['review_id']
