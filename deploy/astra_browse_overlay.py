"""Apply the browse changes to the exact deployed bases, preserving independent edits."""
import hashlib


def overlay(api_root, web_root):
    expected = {
        'frontend/src/components/personalized/JobsWorkspace.jsx': '045f95cb3490bc907702ef390b5e5dc380226efa613a21fc48afccdd72bdc8e9',
        'frontend/src/lib/personalizedJobsApi.js': '138298c7c772366d67509013d87e9c98a9b88e6751a3f8105a0ef686659e3c36',
        'backend/application/personalized_jobs_service.py': 'b369249d94211710a32a7b81b8769487a9cc347ae954214cbe1bff19f9ea1497',
        'backend/api/routes/acquisition_catalog.py': '24032883734423d1f25e4f1a94f46139282981fb287ef17faaf1ef5c19e4fa62',
    }
    changes = {}
    for f,h in expected.items():
        p=(web_root if f.startswith('frontend/') else api_root)/f
        assert hashlib.sha256(p.read_bytes()).hexdigest()==h
        changes[f]=p.read_text()

    def edit(path, old, new):
        assert changes[path].count(old)==1, path
        changes[path]=changes[path].replace(old,new)

    api='backend/api/routes/acquisition_catalog.py'
    service='backend/application/personalized_jobs_service.py'
    workspace='frontend/src/components/personalized/JobsWorkspace.jsx'
    query='frontend/src/lib/personalizedJobsApi.js'
    edit(api,'    filters = _filters_from_query(context.query)',"""    filters = _filters_from_query(context.query)
    if _bool_query(context.query, 'browse_all', False):
        filters['_browse_all'] = True""")
    edit(service,'        explicit_filters = normalize_filters(filters)',"""        request_filters = dict(filters or {})
        browse_all = request_filters.pop('_browse_all', False) is True
        explicit_filters = normalize_filters(request_filters)""")
    edit(service,'        effective_filters.update(explicit_filters)',"""        effective_filters.update(explicit_filters)
        if browse_all:
            # Explicit browsing ignores saved defaults without changing them.
            effective_filters = explicit_filters
            require_role_selection = False""")
    edit(query,'  if (cursor) params.set("cursor", cursor);','''  if (filters.browseAll && !hasSelectedJobFunction(filters) && !filters.companyId) params.set("browse_all", "true");
  if (cursor) params.set("cursor", cursor);''')
    edit(workspace,'const canSearch = external || hasSelectedJobFunction(filters) || Boolean(filters.companyId);','''const browsingAll = Boolean(filters.browseAll && !hasSelectedJobFunction(filters) && !filters.companyId);
  const canSearch = external || browsingAll || hasSelectedJobFunction(filters) || Boolean(filters.companyId);''')
    edit(workspace,'    {canSearch && feedError && !feed ?', '''    {!external && !routeJobId ? <aside className="jobs-feedback" aria-label="Job summaries">
      <Icon>info</Icon>
      <span>Some jobs have no AI summary yet while we improve enrichment. The employer's full description is available.</span>
      {!browsingAll ? <button className="jobs-text-link" type="button" onClick={() => {
        filtersTouchedRef.current = true;
        loadMoreAbortRef.current?.abort();
        setFilters({ ...INITIAL_PERSONALIZED_JOB_FILTERS, browseAll: true });
      }}>Browse all jobs</button> : null}
    </aside> : null}
    {canSearch && feedError && !feed ?''')
    return {f:s.encode() for f,s in changes.items()}
