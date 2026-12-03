import {useCallback, useEffect, useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import {buildLetterExport, letterStorageKey, readLetter} from '../../lib/letterExport';
import './coverLetterDrawer.css';

const suggestions = ['Make the tone more confident and professional','Improve the opening paragraph','Make this more tailored to the job'];
export default function CoverLetterDrawer({job,userId,request,onClose,onApply}) {
  const [initial] = useState(() => readLetter(userId,job.id));
  const [text,setText] = useState(initial?.text || ''), [assetId,setAssetId] = useState(initial?.assetId || '');
  const [assets,setAssets] = useState([]), [revision,setRevision] = useState(null);
  const [updatedAt,setUpdatedAt] = useState(initial?.updatedAt || ''), [tab,setTab] = useState(initial?.text ? 'editor' : 'rewrite');
  const [loading,setLoading] = useState(true), [busy,setBusy] = useState(false), [error,setError] = useState('');
  const [prompt,setPrompt] = useState(''), [downloads,setDownloads] = useState(false), [notice,setNotice] = useState('');
  const [saved,setSaved] = useState(true);
  const dialog = useRef(null), started = useRef(false), alive = useRef(true), inFlight = useRef(false);
  useEffect(() => {
    alive.current = true;
    const previous = document.activeElement;
    dialog.current.showModal();
    Promise.all([request('/documents?limit=500&include_preview_profile=false',{timeoutMs:30000}),request('/resume-preference').catch(() => ({}))]).then(([data,preference]) => {
      if(!alive.current) return;
      const choices = (data.documents || []).filter(asset => asset.asset_id && asset.asset_kind === 'workspace_cv');
      setAssets(choices);
      setAssetId(current => choices.some(asset => asset.asset_id === current) ? current : choices.some(asset => asset.asset_id === preference.asset_id) ? preference.asset_id : choices.length === 1 ? choices[0].asset_id : '');
    }).catch(e => {if(alive.current) setError(e.message || 'Unable to load resumes.');}).finally(() => {if(alive.current) setLoading(false);});
    return () => {alive.current=false;previous?.focus();};
  },[request]);
  useEffect(() => {
    if(!assetId) return;
    let active = true;
    setRevision(null);
    request(`/documents/assets/${encodeURIComponent(assetId)}/editor`,{timeoutMs:60000}).then(data => {
      if(active) {if(!data.editor?.profile) throw new Error('Finish extracting your resume in Documents first.');setRevision(data.editor.revision ?? 0);}
    }).catch(e => {if(active) setError(e.message || 'Unable to read your resume.');});
    return () => {active=false;};
  },[assetId,request]);
  useEffect(() => {
    if(!text.trim()) return;
    try {localStorage.setItem(letterStorageKey(userId,job.id),JSON.stringify({text,assetId,updatedAt}));setSaved(true);} catch {setSaved(false);}
  },[text,assetId,updatedAt,userId,job.id]);
  const generate = useCallback(async (instruction = '', currentText = '') => {
    if(inFlight.current || revision == null || !assetId) return;
    inFlight.current=true;setBusy(true);setError('');setNotice('');
    try {
      const data = await request('/cv-customization/letter',{method:'POST',body:{asset_id:assetId,revision,job_id:job.id,question:instruction,current_text:currentText},timeoutMs:120000});
      if(!alive.current) return;
      if(!data.text?.trim()) throw new Error('No letter was returned. Please retry.');
      setText(data.text);setUpdatedAt(new Date().toISOString());setPrompt('');setNotice(currentText ? 'Your letter has been rewritten.' : 'Your cover letter is ready.');
    } catch(e) {if(alive.current) setError(e.message || 'Unable to generate your cover letter. Please retry.');}
    finally {inFlight.current=false;if(alive.current)setBusy(false);}
  },[request,assetId,revision,job.id]);
  useEffect(() => {
    if(!loading && assetId && revision != null && !text && !started.current) {started.current=true;generate();}
  },[loading,assetId,revision,text,generate]);
  async function download(format) {
    setDownloads(false);setBusy(true);setError('');
    try {
      const data = await request('/cv-customization/letter-export',{method:'POST',body:{asset_id:assetId,revision,job_id:job.id,text,format},timeoutMs:90000});
      const bytes = Uint8Array.from(atob(data.data_base64),character => character.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes],{type:data.mime_type}));
      const anchor=document.createElement('a');anchor.href=url;anchor.download=data.filename;anchor.click();setTimeout(() => URL.revokeObjectURL(url),1000);
    } catch(e) {if(alive.current)setError(e.message || 'Unable to download your letter.');}
    finally {if(alive.current)setBusy(false);}
  }
  async function copy() {
    try {await navigator.clipboard.writeText(text);setNotice('Cover letter copied.');} catch {setError('Clipboard access is unavailable. Select and copy the text in the editor.');}
  }
  return <dialog ref={dialog} className="letter-drawer" aria-labelledby="letter-title" onCancel={event => {event.preventDefault();onClose();}} onClick={event => {if(event.target === dialog.current)onClose();}}>
    <header><button type="button" className="letter-close" aria-label="Close cover letter" onClick={onClose}>×</button><h2 id="letter-title">{text ? 'View Your Cover Letter' : 'Generate Your Cover Letter'}</h2><small>{updatedAt ? `Last updated ${new Date(updatedAt).toLocaleString()}` : 'Created from your resume and this role'}</small></header>
    {error ? <div role="alert" className="letter-error">{error}{error.includes('Runr Sprint') ? <Link to="/pricing">View Runr Sprint</Link> : null}</div> : null}
    {notice ? <div className="letter-notice" role="status">{notice}</div> : null}
    {!loading && (!assetId || !text && revision == null && !busy) ? <div className="letter-source"><label>Source resume<select aria-label="Source resume" value={assetId} onChange={event => {started.current=false;setAssetId(event.target.value);setError('');}}><option value="">Choose your resume</option>{assets.map(asset => <option key={asset.asset_id} value={asset.asset_id}>{asset.display_name || asset.file_name || asset.filename || 'Resume'}</option>)}</select></label>{!assets.length ? <Link to="/documents">Upload a resume to create your letter</Link> : <p>Generation starts when your selected resume is ready.</p>}</div> : null}
    <main><section className="letter-preview" aria-label="Cover letter preview">{text ? <><div className="letter-paper"><button type="button" onClick={() => setTab('editor')} disabled={busy}>✎ Edit</button><iframe title="Cover letter document" sandbox="" srcDoc={buildLetterExport(text)} /></div><span className="letter-pages">Document preview</span></> : <div className="letter-generating" role="status"><span className="material-symbols-outlined" aria-hidden="true">auto_awesome</span><h3>{busy ? 'Generating Your Cover Letter…' : loading || assetId && revision == null ? 'Reading your resume…' : 'Your cover letter starts here'}</h3><p>{busy ? 'This usually takes 10–20 seconds. Longer jobs may take a little more time.' : 'Use your own experience to introduce yourself to this employer.'}</p>{error && assetId && revision != null ? <button type="button" disabled={busy} onClick={() => generate()}>Retry generation</button> : null}</div>}</section>
    <section className="letter-side"><nav aria-label="Cover letter tools"><button type="button" aria-pressed={tab === 'rewrite'} onClick={() => setTab('rewrite')}>AI Rewrite</button><button type="button" aria-pressed={tab === 'editor'} onClick={() => setTab('editor')}>Editor</button></nav>{tab === 'rewrite' ? <div className="letter-rewrite"><p>{text ? '✓ Your cover letter is ready! Want to tweak the tone, length, or any details? Tell Runr.' : 'Runr will draft a letter using your resume and this job.'}</p><div>{suggestions.map(value => <button key={value} type="button" disabled={!text || busy || revision == null} onClick={() => generate(value,text)}>{value}</button>)}</div><label className="letter-prompt"><span>How would you like to change your letter?</span><textarea value={prompt} maxLength={4000} disabled={busy || !text} onChange={event => setPrompt(event.target.value)} placeholder="Tell Runr how you’d like to tweak your cover letter…"/><button type="button" disabled={!prompt.trim() || !text || busy || revision == null} onClick={() => generate(prompt,text)}>Send message ↑</button></label></div> : <div className="letter-editor"><header><h3>Cover Letter Text</h3><button type="button" aria-label="Copy cover letter" disabled={!text} onClick={copy}>Copy</button></header><textarea aria-label="Cover letter text" value={text} maxLength={16000} disabled={busy} onChange={event => {setText(event.target.value);setUpdatedAt(new Date().toISOString());}} /></div>}</section></main>
    <footer><small>{saved ? 'Saved on this device. Review before applying.' : 'Device storage unavailable. Download to keep your letter.'}</small><div className="letter-download"><button type="button" disabled={!text.trim() || busy || revision == null} aria-expanded={downloads} onClick={() => setDownloads(value => !value)}>↓ Download</button>{downloads ? <div role="menu"><button type="button" role="menuitem" onClick={() => download('pdf')}>Download by PDF</button><button type="button" role="menuitem" onClick={() => download('docx')}>Download by Word (.docx)</button></div> : null}</div><button type="button" disabled={!text || busy || revision == null} onClick={() => generate()}>Regenerate</button>{job.applicationEntryUrl ? <a href={job.applicationEntryUrl} target="_blank" rel="noreferrer" className="letter-apply" onClick={() => {onApply?.();onClose();}}>Apply now ↗</a> : null}</footer>
  </dialog>;
}
