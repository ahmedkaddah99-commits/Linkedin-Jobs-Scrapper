import {useEffect, useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import CoverLetterDrawer from './CoverLetterDrawer';

export default function ApplicationPreparation(props) {
  return props.initialTask === 'letter' ? <CoverLetterDrawer {...props}/> : <PreparationTasks {...props}/>;
}
function PreparationTasks({job, userId, request, onClose, onCustomize, initialTask = 'resume'}) {
  const dialog = useRef(null), sequence = useRef(0);
  const key = `runr.preparation.v1:${userId}:${job.id}`;
  const [task, setTask] = useState(['resume','letter','answer','assistant'].includes(initialTask) ? initialTask : 'resume'), [assets, setAssets] = useState([]);
  const [assetId, setAssetId] = useState(''), [revision, setRevision] = useState(null);
  const [question, setQuestion] = useState(''), [drafts, setDrafts] = useState({});
  const [loading, setLoading] = useState(true), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [storageReady, setStorageReady] = useState(false), [saved, setSaved] = useState(true);
  useEffect(() => {
    const previous = document.activeElement;
    dialog.current.showModal();
    let restoredAssetId = "";
    try { const data = JSON.parse(localStorage.getItem(key) || 'null'); if (data) { restoredAssetId = data.assetId || ''; setAssetId(restoredAssetId); setDrafts(data.drafts || {}); setQuestion(data.question || ''); } } catch { setSaved(false); }
    setStorageReady(true);
    let active = true;
    Promise.all([request('/documents?limit=500&include_preview_profile=false', {timeoutMs:30000}),request('/resume-preference').catch(() => ({}))]).then(([data,preference]) => {
      if (active) {const choices=(data.documents || []).filter(a => a.asset_id && a.asset_kind === 'workspace_cv');setAssets(choices);if(!restoredAssetId && choices.some(a => a.asset_id === preference.asset_id))setAssetId(preference.asset_id);}
    }).catch(e => { if (active) setError(e.message || 'Unable to load resumes.'); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; sequence.current++; previous?.focus(); };
  }, [key, request]);
  useEffect(() => {
    if (!storageReady) return;
    try { localStorage.setItem(key, JSON.stringify({assetId, drafts, question})); setSaved(true); } catch { setSaved(false); }
  }, [key, assetId, drafts, question, storageReady]);
  useEffect(() => {
    if (!assetId) { setRevision(null); return; }
    let active = true;
    setRevision(null); setError('');
    request(`/documents/assets/${encodeURIComponent(assetId)}/editor`, {timeoutMs:60000}).then(data => {
      if (active) { if (!data.editor?.profile) throw new Error('Finish extracting this resume in Documents first.'); setRevision(data.editor.revision ?? 0); }
    }).catch(e => { if (active) setError(e.message || 'Unable to read this resume.'); });
    return () => { active = false; };
  }, [assetId, request]);
  async function generate() {
    const current = ++sequence.current, requestedTask = task;
    setBusy(true); setError('');
    try {
      const data = await request(`/cv-customization/${requestedTask}`, {method:'POST', body:{asset_id:assetId, revision, job_id:job.id, question:requestedTask === 'answer' || requestedTask === 'assistant' ? question : ''}, timeoutMs:120000});
      if (current !== sequence.current) return;
      if (!data.text) throw new Error('No draft was returned. Please retry.');
      setDrafts(previous => ({...previous, [requestedTask]:{text:data.text,evidence:data.evidence || []}}));
    } catch (e) { if (current === sequence.current) setError(e.message || 'Unable to prepare this draft. Please retry.'); }
    finally { if (current === sequence.current) setBusy(false); }
  }
  function download() {
    const url = URL.createObjectURL(new Blob([drafts[task]?.text || ''], {type:'text/plain;charset=utf-8'}));
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = `${job.company}-${task}.txt`; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  if(task === 'letter') return <CoverLetterDrawer job={job} userId={userId} request={request} onClose={onClose}/>;
  return <dialog className="preparation-dialog" ref={dialog} onCancel={event => {event.preventDefault(); onClose();}} onClick={event => {if (event.target === dialog.current) onClose();}} aria-labelledby="preparation-title">
    <header><div><small>APPLICATION PREPARATION</small><h2 id="preparation-title">{job.title}</h2><p>{job.company}</p></div><button type="button" className="reference-icon-button" aria-label="Close application preparation" onClick={onClose}>×</button></header>
    <nav aria-label="Preparation tasks">{[['resume','Tailor resume'],['letter','Cover letter'],['answer','Question response'],['assistant','Ask Runr']].map(([id,label]) => <button type="button" key={id} disabled={busy} aria-current={task === id ? 'page' : undefined} onClick={() => setTask(id)}>{label}</button>)}</nav>
    <div className="preparation-dialog__body">
      {task === 'resume' ? <section className="preparation-start"><span className="material-symbols-outlined" aria-hidden="true">description</span><h3>Bring your relevant experience forward</h3><p>Review your CV quality, understand your alignment with this role, fix individual sections and save a tailored version.</p><button className="jobs-primary-button" type="button" onClick={() => onCustomize(assetId)}>Choose resume and tailor</button><Link to={`/documents?job=${encodeURIComponent(job.id)}`}>Upload or manage resumes</Link></section> : <>
      <label className="preparation-field">Source resume<select value={assetId} disabled={loading || busy} onChange={event => {setAssetId(event.target.value); setDrafts({});}}><option value="">{loading ? 'Loading your resumes…' : 'Choose an uploaded resume'}</option>{assets.map(a => <option key={a.asset_id} value={a.asset_id}>{a.display_name || a.file_name || a.filename || 'Resume'}</option>)}</select></label>
      {!loading && !assets.length ? <p>Upload a resume to ground your draft in your experience. <Link to={`/documents?job=${encodeURIComponent(job.id)}`}>Upload resume</Link></p> : null}
      {task === 'answer' || task === 'assistant' ? <label className="preparation-field">{task === 'answer' ? 'Application question' : 'What would you like to know about this role?'}<textarea maxLength={4000} rows={3} value={question} onChange={event => setQuestion(event.target.value)} placeholder={task === 'answer' ? 'Paste the employer’s question…' : 'How does my experience fit this role?'} /></label> : null}
      <button className="jobs-primary-button" type="button" disabled={busy || !assetId || revision == null || ((task === 'answer' || task === 'assistant') && !question.trim())} onClick={generate}>{busy ? 'Preparing your draft…' : drafts[task] ? 'Regenerate draft' : task === 'letter' ? 'Create cover letter' : task === 'answer' ? 'Draft response' : 'Ask Runr'}</button>
      {busy ? <p role="status">Reading the selected resume and job. Your original documents remain unchanged.</p> : null}
      {drafts[task] ? <section className="preparation-review"><label className="preparation-field">Review and edit<textarea rows={13} value={drafts[task].text} onChange={event => setDrafts(previous => ({...previous,[task]:{...previous[task],text:event.target.value}}))} /></label>{drafts[task].evidence?.length ? <details><summary>Supporting resume evidence</summary><ul>{drafts[task].evidence.map((quote,i) => <li key={i}>{quote}</li>)}</ul></details> : null}<p>Check every claim before using this draft.</p><button className="jobs-outline-button" type="button" onClick={download}>Download draft</button></section> : null}
      </>}
      {error ? <p role="alert" className="preparation-error">{error}</p> : null}
    </div><footer><span>{saved ? 'Drafts saved on this device for this job' : 'Device storage unavailable — download your draft to keep it'}</span><button type="button" className="jobs-outline-button" onClick={onClose}>Return to job</button></footer>
  </dialog>;
}
