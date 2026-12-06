import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useSession } from '../context/SessionContext';
import { clearApiResourceCache } from '../hooks/apiResourceCache';
import './resumeUpload.css';

const Context = createContext(null);
const storageKey = 'runr.resumeUpload';
export const useResumeUpload = () => useContext(Context);
function savedUpload() {
  try { return JSON.parse(sessionStorage.getItem(storageKey)) || null; } catch { return null; }
}
function changed() {
  clearApiResourceCache('documents:all');
  window.dispatchEvent(new Event('runr:documents-changed'));
}

// Lives above the route boundary: browsing never stops upload status polling.
export default function ResumeUploadProvider({ children }) {
  const { request } = useSession();
  const navigate = useNavigate();
  const [upload, setUpload] = useState(savedUpload);
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const input = useRef(null), operation = useRef(null), dialog = useRef(null), opener = useRef(null);
  const current = useRef(upload);
  current.current = upload;
  useEffect(() => {
    if (upload?.assetId && upload.statusUrl) sessionStorage.setItem(storageKey, JSON.stringify(upload));
    else sessionStorage.removeItem(storageKey);
  }, [upload]);

  useEffect(() => {
    if (upload?.phase !== 'processing' || !upload.statusUrl) return;
    let active = true, timer;
    async function poll() {
      try {
        const status = await request(upload.statusUrl.replace(/^\/v1/, ''));
        if (!active) return;
        if (status.status === 'ready') {
          setUpload(value => ({ ...value, phase: 'success', assetId: status.asset_id || value.assetId }));
          changed(); setVisible(true); return;
        }
        if (status.status === 'failed') throw new Error('We couldn’t finish analyzing this resume. Please try uploading it again.');
        timer = setTimeout(poll, 1500);
      } catch (e) {
        if (!active) return;
        setError(e.message); setUpload(value => ({ ...value, phase: 'failed' })); setVisible(true); changed();
      }
    }
    timer = setTimeout(poll, 1000);
    return () => { active = false; clearTimeout(timer); };
  }, [upload?.phase, upload?.statusUrl, request]);

  useEffect(() => {
    if (!visible) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialog.current?.focus();
    function keydown(event) {
      if (event.key === 'Escape' && (!current.current || ['choose', 'failed'].includes(current.current.phase))) setVisible(false);
      if (event.key !== 'Tab') return;
      const controls = [...dialog.current.querySelectorAll('button:not(:disabled), input:not([type=file])')];
      const first = controls[0], last = controls.at(-1);
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog.current)) { event.preventDefault(); first?.focus(); }
    }
    document.addEventListener('keydown', keydown);
    return () => { document.body.style.overflow = previousOverflow; document.removeEventListener('keydown', keydown); opener.current?.focus(); };
  }, [visible]);

  function open(job = '') {
    opener.current = document.activeElement;
    if (!current.current || ['failed', 'choose'].includes(current.current.phase)) {
      setUpload({ phase: 'choose', job }); setError('');
    }
    setVisible(true);
  }
  async function removePending(value) {
    if (value?.assetId && value.phase !== 'success') {
      await request(`/documents/assets/${encodeURIComponent(value.assetId)}`, { method: 'DELETE' }); changed();
    }
  }
  async function cancel() {
    if (busy) return;
    const token = operation.current;
    if (token) token.cancelled = true;
    setBusy(true); setError('');
    try { await removePending(current.current); setUpload(null); setVisible(false); }
    catch { if (token) token.cancelled = false; setError('Could not cancel this upload. Please try again.'); }
    finally { setBusy(false); }
  }
  async function start(file) {
    if (!file) return;
    if (!/\.(pdf|docx?)$/i.test(file.name)) { setError('Please upload a PDF or Word document.'); return; }
    if (file.size > 10 * 1024 * 1024) { setError('Your file exceeds 10MB. Please choose a smaller file.'); return; }
    if (!file.size) { setError('This file is empty. Please choose a PDF or Word document.'); return; }
    const token = { cancelled: false }; operation.current = token;
    const job = current.current?.job || '';
    setError(''); setUpload({ phase: 'uploading', filename: file.name, name: file.name.replace(/\.[^.]+$/, ''), target: '', job });
    try {
      const body = new FormData(); body.append('document_file', file);
      const result = await request(`/documents/upload?${new URLSearchParams({ asset_kind: 'workspace_cv', display_name: file.name, purposes: 'extract_career_facts,include_in_applications' })}`, { method: 'POST', body, timeoutMs: 60000 });
      const next = { phase: result.status === 'ready' ? 'success' : 'processing', assetId: result.asset?.asset_id || result.asset_id,
        statusUrl: result.status_url, filename: file.name, name: file.name.replace(/\.[^.]+$/, ''), target: '', job };
      if (token.cancelled) { await removePending(next); return; }
      if (!next.assetId || (next.phase === 'processing' && !next.statusUrl)) throw new Error('The upload could not be started. Please try again.');
      setUpload(next); changed();
    } catch (e) {
      if (token.cancelled) return;
      setError(e.message || 'Unable to upload this resume.'); setUpload(value => ({ ...value, phase: 'failed' }));
    }
  }
  async function finish(syncProfile) {
    if (!upload.name.trim()) { setError('Please enter a resume name.'); return; }
    setBusy(true); setError('');
    try {
      await request(`/documents/assets/${encodeURIComponent(upload.assetId)}/details`, { method: 'PUT', body: { display_name: upload.name.trim(), target_job_title: upload.target.trim() } });
      if (syncProfile) {
        const data = await request(`/documents/assets/${encodeURIComponent(upload.assetId)}/editor`);
        await request('/settings', { method: 'PUT', body: { profile: data.editor.profile } });
        clearApiResourceCache('settings');
      }
      changed(); setVisible(false); setUpload(null);
      navigate(syncProfile ? '/profile' : `/documents/assets/${encodeURIComponent(upload.assetId)}/edit?review=1${upload.job ? `&job=${encodeURIComponent(upload.job)}` : ''}`);
    } catch (e) { setError(e.message || 'Unable to save these details. Please try again.'); }
    finally { setBusy(false); }
  }
  const phase = upload?.phase || 'choose';
  const processing = ['uploading', 'processing'].includes(phase);
  return <Context.Provider value={{ open, uploading: processing, assetId: upload?.assetId }}>
    {children}
    <input aria-label="Resume file" ref={input} hidden type="file" accept=".pdf,.doc,.docx" onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; void start(file); }} />
    {visible ? <div className="resume-upload-backdrop" onMouseDown={event => { if (event.target === event.currentTarget && phase === 'choose') setVisible(false); }}>
      <section ref={dialog} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="resume-upload-title" className={`resume-upload-dialog resume-upload-dialog--${phase}`}>
        {phase === 'choose' || phase === 'failed' ? <button className="resume-upload-close" type="button" aria-label="Close" onClick={() => setVisible(false)}>×</button> : null}
        {phase === 'choose' ? <>
          <h2 id="resume-upload-title">Upload Resume to Get Started</h2>
          <img className="resume-upload-art" src="/assets/resume-upload/upload.svg" alt="" width="88" height="88" />
          <p className="resume-upload-file-tip">Files should be in PDF or Word format and must not exceed 10MB in size.</p>
          <button className="resume-upload-primary" type="button" onClick={() => input.current.click()}>Upload</button>
        </> : processing ? <>
          <h2 id="resume-upload-title">Analyzing Your Resume</h2>
          <div className="resume-upload-progress" role="progressbar" aria-label="Analyzing resume"><span /><span /></div>
          <p className="resume-upload-processing-tip">Tip: We'll notify you as soon as the upload is complete. Feel free to continue browsing Runr in the meantime!</p>
          <div className="resume-upload-actions"><button className="resume-upload-primary" type="button" onClick={() => setVisible(false)}>Continue Browsing</button><button className="resume-upload-secondary" type="button" disabled={busy} onClick={() => void cancel()}>{busy ? 'Cancelling…' : 'Cancel Upload'}</button></div>
        </> : phase === 'success' ? <>
          <img className="resume-upload-success-art" src="/assets/resume-upload/success.svg" width="128" height="128" alt="" />
          <h2 id="resume-upload-title">Upload Success!</h2><p className="resume-upload-subtitle">Let's confirm a few details for future reference.</p>
          <form onSubmit={event => { event.preventDefault(); void finish(false); }}>
            <label><span>Resume Name</span><input aria-required="true" required maxLength={200} placeholder="Enter resume name" value={upload.name} onChange={event => setUpload(value => ({ ...value, name: event.target.value }))} /></label>
            <label><span>Target Job Title</span><input maxLength={200} placeholder="Enter the job title you're aiming for (e.g., Product Manager)" value={upload.target} onChange={event => setUpload(value => ({ ...value, target: event.target.value }))} /></label>
            <div className="resume-upload-actions"><button className="resume-upload-primary" disabled={busy} type="submit">{busy ? 'Saving…' : 'View My Resume'}</button><button className="resume-upload-secondary" disabled={busy} type="button" onClick={() => void finish(true)}>Update to Profile</button></div>
          </form>
        </> : <>
          <h2 id="resume-upload-title">Resume Upload Failed</h2>
          <p className="resume-upload-subtitle">We couldn't finish uploading your resume.</p>
          <div className="resume-upload-actions"><button className="resume-upload-primary" type="button" onClick={() => { setError(''); setUpload({ phase: 'choose', job: upload?.job }); }}>Upload New Resume</button><button className="resume-upload-secondary" type="button" onClick={() => { setVisible(false); navigate('/documents'); }}>Back to My Resumes</button></div>
        </>}
        {error ? <p className="resume-upload-error" role="alert">{error}</p> : null}
      </section>
    </div> : null}
  </Context.Provider>;
}
