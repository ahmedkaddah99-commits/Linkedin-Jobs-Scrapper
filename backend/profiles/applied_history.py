"""Project catalog application dispositions into the existing application history."""
from __future__ import annotations
from hashlib import sha256
from urllib.parse import quote


def application_records(application, user, records: list[dict]) -> list[dict]:
    result = list(records)
    loader = getattr(getattr(application.repositories, 'personalized_jobs_store', None), 'list_dispositions', None)
    if not callable(loader): return result
    known = {item.get('canonical_job_id') for item in records}
    for job_id, disposition in loader(user.user_id, states=('applied',)).items():
        if job_id in known: continue
        job = application.get_personalized_job_detail(user.user_id, job_id)
        if not job: continue
        identifier = 'external_personalized_' + sha256(f'{user.user_id}:{job_id}'.encode()).hexdigest()[:24]
        company = job.get('company')
        if isinstance(company, dict): company = company.get('name') or company.get('canonical_name') or ''
        location = job.get('location') or job.get('location_text') or ''
        if not isinstance(location, str): location = ''
        profile = (job.get('company_detail') or {}).get('profile') or {}
        result.append({'application_id':identifier, 'review_id':identifier, 'canonical_job_id':job_id,
                       'title':job.get('title') or 'Applied role', 'company':company or '', 'location':location,
                       'tracker_status':'applied', 'application_status':'Applied',
                       'application_date':disposition.get('applied_at') or disposition.get('updated_at') or '',
                       'placed_in_tracker_at':disposition.get('applied_at') or disposition.get('updated_at') or '',
                       'source':'personalized_jobs', 'job_workspace_url':f'/jobs/{quote(str(job_id), safe="")}',
                       'company_logo_url':profile.get('logo_url') or '', 'work_arrangement':job.get('work_arrangement') or '', 'salary':job.get('salary'),
                       'apply_link':job.get('apply_url') or job.get('source_url') or ''})
    return result
