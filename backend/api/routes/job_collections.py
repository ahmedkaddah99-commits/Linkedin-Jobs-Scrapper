from backend.api.routes.registry import RouteRegistry


def register_routes(registry: RouteRegistry):
    registry.exact('GET',('job-collections','saved'),saved_jobs,auth_required=True,name='job_collections.saved')


def saved_jobs(context):
    user, _ = context.require_identity()
    store = context.application.repositories.personalized_jobs_store
    if store is None:
        context.send_error(503,'saved_jobs_unavailable','Saved jobs are temporarily unavailable.'); return
    try:
        offset = int((context.query.get('cursor') or ['0'])[0])
        if not 0 <= offset <= 100000: raise ValueError()
    except (ValueError,TypeError):
        context.send_error(422,'invalid_cursor','Reload your saved jobs to continue.'); return
    dispositions = store.list_dispositions(user.user_id,states=('saved',))
    entries = sorted(dispositions.items(),key=lambda item:(item[1].get('updated_at',''),item[0]),reverse=True)
    jobs = []
    unavailable = 0
    plan = context.application.get_user_plan_id(user.user_id)
    fields = ('canonical_job_id','posting_id','title','company','location','salary','posted_at','work_arrangement','employment_type','experience_level','experience_levels','match_intelligence','availability','company_profile','company_detail','applicant_intelligence','current_version_id')
    for job_id, _ in entries[offset:offset+25]:
        detail = context.application.get_personalized_job_detail(user.user_id,job_id,plan_id=plan)
        if detail:
            jobs.append({**{key:detail[key] for key in fields if key in detail},'user_state':'saved'})
        else: unavailable += 1
    context.send_json({'jobs':jobs,'total':len(entries),'unavailable_in_page':unavailable,'next_cursor':str(offset+25) if offset+25 < len(entries) else None},headers={'Cache-Control':'no-store'})
