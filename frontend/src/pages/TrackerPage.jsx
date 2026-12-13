import {useMemo, useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import {useSession} from '../context/SessionContext';
import {useApiResource} from '../hooks/useApiResource';
import AccountSetupPanel from '../components/personalized/AccountSetupPanel';
import {applicationStatus, APPLIED_STATUSES, appliedDate, csvApplications} from '../lib/appliedJobs';
import './appliedJobs.css';
import {jobLocations,salaryText,workModelLabel} from '../lib/jobCardPresentation';

export default function TrackerPage() {
  const {user} = useSession();
  return <AppliedHistory key={user?.user_id || 'signed-out'} />;
}

function AppliedHistory() {
  const {request} = useSession();
  const [detail, setDetail] = useState(null);
  const vacancy = useRef(null);
  async function showVacancy(item) {
    setBusy(true);
    setError('');
    try {
      const result = await request(`/tracker/${encodeURIComponent(item.review_id)}/details`, {timeoutMs:60000});
      setDetail(result.item || result);
      vacancy.current?.showModal();
    } catch (e) {
      setError(e.message || 'Unable to load the saved job.');
    } finally {setBusy(false);}
  }
  const resource = useApiResource(async () => {
    const items = [];
    for (let offset = 0; ; offset += 200) {
      const page = await request(`/tracker?view=board&explicit_only=true&limit=200&offset=${offset}`, {timeoutMs:60000});
      items.push(...(page.items || []).filter(item => !['not_applied','unknown'].includes(item.tracker_status)));
      if ((page.items || []).length < 200) return {items};
    }
  }, [request], {backgroundRefresh:false});
  const [query, setQuery] = useState(''), [status, setStatus] = useState('all'), [ascending, setAscending] = useState(false);
  const [manage, setManage] = useState(false), [selected, setSelected] = useState(new Set());
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [resumeFiles, setResumeFiles] = useState({});
  const deleteDialog = useRef(null);
  const rows = useMemo(() => (resource.data?.items || []).filter(item =>
    `${item.title} ${item.company}`.toLowerCase().includes(query.trim().toLowerCase()) &&
    (status === 'all' || applicationStatus(item) === status)
  ).sort((a,b) => (((Date.parse(appliedDate(a)) || 0) - (Date.parse(appliedDate(b)) || 0)) || String(a.review_id).localeCompare(String(b.review_id))) * (ascending ? 1 : -1)), [resource.data, query, status, ascending]);
  const selectedRows = rows.filter(row => selected.has(row.review_id));
  const allSelected = rows.length > 0 && selectedRows.length === rows.length;
  function resetSelection() {setSelected(new Set());}
  function toggle(id) {setSelected(current => {const next = new Set(current); if(next.has(id)) next.delete(id); else next.add(id); return next;});}
  async function changeStatus(value, items) {
    setBusy(true); setError(''); setNotice('');
    const failed = [];
    // These records share account metadata. Serialize writes to preserve every status.
    for(const item of items) {
      try {await request(`/tracker/${encodeURIComponent(item.review_id)}`, {method:'PUT',body:{tracker_status:value}});}
      catch {failed.push(item);}
    }
    setSelected(new Set(failed.map(item => item.review_id)));
    try {await resource.refresh({showLoading:false});} catch {setError('Changes were saved, but the list could not refresh. Try reloading.');}
    if(failed.length) setError(`${failed.length} application status changes failed. Retry the selected applications.`);
    else setNotice('Application status updated.');
    setBusy(false);
  }
  async function deleteSelected() {
    deleteDialog.current.close(); setBusy(true); setError(''); setNotice('');
    try {
      const result = await request('/tracker/applied/bulk', {method:'DELETE',body:{review_ids:selectedRows.map(item => item.review_id)}});
      const deleted = new Set((result.deleted || []).map(item => item.review_id));
      setSelected(new Set(selectedRows.filter(item => !deleted.has(item.review_id)).map(item => item.review_id)));
      await resource.refresh({showLoading:false});
      if(deleted.size !== selectedRows.length) setError('Some applications could not be deleted. They remain selected.');
      else setNotice('Selected applications deleted.');
    } catch(e) {setError(e.message || 'Unable to delete applications.');}
    finally {setBusy(false);}
  }
  function exportRows() {
    const url = URL.createObjectURL(new Blob(['\uFEFF',csvApplications(rows)], {type:'text/csv;charset=utf-8'}));
    const anchor = document.createElement('a'); anchor.href=url; anchor.download='Runr-applied-jobs.csv'; anchor.click(); setTimeout(() => URL.revokeObjectURL(url),1000);
  }
  async function showResume(item) {
    setBusy(true); setError('');
    try {
      const data = await request(`/tracker/${encodeURIComponent(item.review_id)}/details`, {timeoutMs:60000});
      const entry = data.item || data;
      setResumeFiles(current => ({...current,[item.review_id]:(entry.documents || []).filter(doc => doc.job_id === item.job_id && /resume|\bcv\b/i.test(`${doc.kind || ''} ${doc.document_type || ''} ${doc.label || ''} ${doc.name || ''}`))}));
    } catch(e) {setError(e.message || 'Unable to load application documents.');}
    finally {setBusy(false);}
  }
  const options = APPLIED_STATUSES.map(([value,label]) => <option key={value} value={value}>{label}</option>);
  return <div className="applied-page"><section className="applied-main" aria-label="Applied jobs">
    <div className="applied-toolbar">{manage ? <><p>Select jobs to change their status or delete them.</p><div role="group" aria-label="Manage selected applications"><select aria-label="Change selected application statuses" value="" disabled={busy || !selectedRows.length} onChange={event => changeStatus(event.target.value,selectedRows)}><option value="">Change status</option>{options}</select><button type="button" disabled={busy || !selectedRows.length} onClick={() => deleteDialog.current.showModal()}>Delete</button><button type="button" disabled={busy} onClick={() => {setManage(false);resetSelection();}}>Done</button></div></> : <><label className="applied-search"><span className="material-symbols-outlined" aria-hidden="true">search</span><input aria-label="Search applied jobs by title or company" placeholder="Search in your applied history" value={query} onChange={event => {setQuery(event.target.value);resetSelection();}} /></label><div role="group" aria-label="Applied list actions"><span title="Export applications matching your search and status filter as CSV." aria-label="About exporting applications" tabIndex="0">ⓘ</span><button type="button" disabled={!rows.length || busy} onClick={exportRows}>Export</button><button type="button" disabled={busy || !rows.length} onClick={() => {setManage(true);setNotice('');}}>Manage list</button></div></>}</div>
    {resource.error || error ? <p role="alert" className="applied-error">{error || resource.error}<button type="button" disabled={busy} onClick={() => resource.refresh()}>Retry</button></p> : null}
    {notice ? <p role="status">{notice}</p> : null}
    <div className="applied-table-scroll"><table aria-label="Applied jobs"><thead><tr><th>{manage ? <label><input type="checkbox" aria-label="Select all applications matching the current filters" checked={allSelected} disabled={busy || !rows.length} onChange={() => setSelected(allSelected ? new Set() : new Set(rows.map(item => item.review_id)))} />{selectedRows.length} Selected</label> : `Jobs (${rows.length})`}</th><th><button type="button" onClick={() => setAscending(value => !value)} aria-label={`Sort by applied date ${ascending ? 'newest' : 'oldest'} first`}>Applied on {ascending ? '↑' : '↓'}</button></th><th><select aria-label="Filter application status" value={status} disabled={busy} onChange={event => {setStatus(event.target.value);resetSelection();}}><option value="all">Status: All</option>{options}</select></th><th>Resume</th></tr></thead><tbody aria-label="Applied jobs list">{rows.map(item => <tr key={item.review_id} data-selected={selected.has(item.review_id)}><td><div className="applied-job">{manage ? <input type="checkbox" aria-label={`Select application for ${item.title} at ${item.company}`} checked={selected.has(item.review_id)} disabled={busy} onChange={() => toggle(item.review_id)} /> : null}<span className="applied-company-mark" aria-hidden="true">{/^https?:\/\//i.test(item.company_logo_url || '') ? <img src={item.company_logo_url} alt={''} onError={event => {event.currentTarget.style.display='none';}}/> : (item.company || '?').slice(0,2).toUpperCase()}</span><div><small>{item.company}</small>{manage ? <button className="applied-job-title" type="button" onClick={() => toggle(item.review_id)}>{item.title}</button> : <button className="applied-job-title" type="button" disabled={busy} onClick={() => showVacancy(item)}>{item.title}</button>}
      {item.source_status === 'closed' && <p className="applied-closed">Closed at source</p>}<p>{jobLocations(item.location).join('; ') || 'Location unavailable'}</p>{workModelLabel(item.work_arrangement) || salaryText(item) ? <p>{[workModelLabel(item.work_arrangement),salaryText(item)].filter(Boolean).join(' · ')}</p> : null}</div></div></td><td>{appliedDate(item) ? new Date(appliedDate(item)).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric'}) : '—'}</td><td><select aria-label={`Application status for ${item.title}`} value={applicationStatus(item)} disabled={manage || busy} onChange={event => changeStatus(event.target.value,[item])}>{options}</select></td><td>{Object.hasOwn(resumeFiles,item.review_id) ? resumeFiles[item.review_id].length ? resumeFiles[item.review_id].map((doc,index) => /^https?:\/\//i.test(doc.download_url || '') ? <a key={index} href={doc.download_url} target="_blank" rel="noreferrer">{doc.label || doc.name || 'Resume'}</a> : <span key={index}>Resume unavailable</span>) : <span>—</span> : item.has_generated_cv ? <button type="button" className="applied-resume" disabled={busy} onClick={() => showResume(item)}>View resume</button> : <span>—</span>}</td></tr>)}</tbody></table></div>
    {!rows.length ? <div className="applied-empty" role="status">{resource.loading ? 'Loading your applications…' : query || status !== 'all' ? 'No applications match these filters.' : <>Your applied jobs will appear here.<Link to="/jobs">Find your next role</Link></>}</div> : null}
    <dialog className="applied-vacancy" ref={vacancy} onClose={() => setDetail(null)} aria-labelledby="applied-vacancy-title">
      <button type="button" onClick={() => vacancy.current.close()}>Close</button>
      {detail && <>
        <h2 id="applied-vacancy-title">{detail.title}</h2>
        <p>{[detail.company, detail.location].filter(Boolean).join(' ? ')}</p>
        <p>{detail.application_status} ? {appliedDate(detail)?.slice(0,10)}</p>
        {detail.source_status === 'closed' && <p className="applied-closed">Closed at source {detail.source_closed_at?.slice(0,10)}</p>}
        {detail.notes && <><h3>My notes</h3><p>{detail.notes}</p></>}
        {detail.status_history?.length > 0 && <><h3>Application history</h3>
          <ol>{detail.status_history.map((event,i) => <li key={i}>{event.changed_at?.slice(0,10)} ? {event.to_status}</li>)}</ol></>}
        <h3>Job description at application</h3>
        <div className="applied-description">{detail.full_description || 'No description was recorded.'}</div>
        {[...new Set([detail.source_url, detail.apply_link])].filter(url => /^https?:\/\//i.test(url || '')).map(url =>
          <p key={url}>{detail.source_status === 'closed' ? url : <a href={url} target="_blank" rel="noreferrer">{url}</a>}</p>)}
      </>}
    </dialog>
    <dialog ref={deleteDialog} className="applied-delete-dialog" aria-labelledby="delete-applications-title"><h2 id="delete-applications-title">Delete {selectedRows.length} applications?</h2><p>This removes the selected records from your applied history.</p><button type="button" onClick={() => deleteDialog.current.close()}>Cancel</button><button type="button" onClick={deleteSelected}>Delete applications</button></dialog>
  </section><AccountSetupPanel /></div>;
}
