import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal, flushSync } from 'react-dom';
import { assessCv, draftKey, normalizeCv, readDraft, requirementsForJob, saveDraft, SECTION_LABELS } from '../../lib/cvCustomization.js';
import CvAssessment, { Score } from './CvAssessment.jsx';
import CvIcon from './CvIcon.jsx';
import CvEnhancements from './CvEnhancements.jsx';
import CvPreview from './CvPreview.jsx';
import CvSideEditor from './CvSideEditor.jsx';
import CvChangeReview from './CvChangeReview.jsx';
import { reconcileTextFormats } from '../../lib/cvTextFormatting.js';
import './cvCustomization.css';

const initialOptions = () => ({sections:['summary','skills','experience','projects'],keywords:[],scope:'full',confirmations:{}});
export default function CvCustomization({job,userId,request,onClose,initialAssetId='',initialConfirmations={}}) {
  const modal = useRef(null), sequence = useRef(0), editGroup = useRef(null);
  const [selection,setSelection] = useState(''),[pendingFocus,setPendingFocus] = useState('');
  const [assets,setAssets] = useState([]),[assetId,setAssetId] = useState(''),[revision,setRevision] = useState(0),[source,setSource] = useState(null);
  const [requirements,setRequirements] = useState(requirementsForJob(job));
  const [requirementsReady,setRequirementsReady] = useState(false);
  const [loading,setLoading] = useState(true),[error,setError] = useState(''),[busy,setBusy] = useState(false),[retryEdit,setRetryEdit]=useState(null);
  const [step,setStep] = useState(0),[draft,setDraft] = useState(null),[options,setOptions] = useState(initialOptions);
  const [style,setStyle] = useState({font:'sans',accent:'#000000'}),[history,setHistory] = useState([]),[tab,setTab] = useState('rewrite');
  const [inline,setInline] = useState(false),[exporting,setExporting] = useState(false),[saved,setSaved] = useState(''),[versions,setVersions] = useState([]);
  const [instruction,setInstruction] = useState(''),[messages,setMessages] = useState([]),[menu,setMenu] = useState(false),[generationNotice,setGenerationNotice]=useState('');
  const baseline = useMemo(() => source ? assessCv(source,requirements) : null,[source,requirements]);
  const assessment = useMemo(() => draft ? assessCv(draft,requirements) : null,[draft,requirements]);
  const key = draftKey(userId,requirementsForJob(job),assetId,revision);
  function close() {flushSync(() => document.activeElement?.blur());onClose();}
  useEffect(() => {
    const previous=document.activeElement, overflow=document.body.style.overflow;
    const siblings=[...document.body.children].filter(n => n !== modal.current?.parentElement && n.tagName !== 'SCRIPT');
    const inert=siblings.map(n => n.inert); siblings.forEach(n => {n.inert=true;});document.body.style.overflow='hidden';
    modal.current?.querySelector('button')?.focus();
    function keyboard(e) {
      if(e.key==='Escape') {e.preventDefault();close();}
      if(e.key!=='Tab')return;
      const nodes=[...modal.current.querySelectorAll('button:not(:disabled),a[href],input:not(:disabled),textarea,select,[tabindex="0"],summary')].filter(n => n.getClientRects().length), first=nodes[0],last=nodes.at(-1);
      if(e.shiftKey && document.activeElement===first){e.preventDefault();last?.focus();}else if(!e.shiftKey && document.activeElement===last){e.preventDefault();first?.focus();}
    }
    document.addEventListener('keydown',keyboard);
    return () => {sequence.current++;document.removeEventListener('keydown',keyboard);document.body.style.overflow=overflow;siblings.forEach((n,i)=>{n.inert=inert[i];});previous?.focus();};
  },[]);
  useEffect(() => {
    let active=true;
    Promise.all([request('/documents?limit=500&include_preview_profile=false',{timeoutMs:30000}),request('/resume-preference').catch(()=>({}))]).then(([result,preference])=>{
      if(!active)return;
      const choices=(result.documents || []).filter(a=>a.asset_id && (a.asset_kind==='workspace_cv' || /cv|resume/i.test(a.document_type || '')));
      setAssets(choices);
      const ready=choices.filter(a=>!a.status || a.status==='ready');
      const selected=ready.find(a=>a.asset_id===initialAssetId) || ready.find(a=>a.asset_id===preference.asset_id)
        || ready.find(a=>!a.is_generated && a.source_origin!=='generated' && !a.asset_id.startsWith('tailored_')) || ready[0];
      if(selected)selectAsset(selected.asset_id);else setLoading(false);
    }).catch(e=>{if(active){setError(e.message);setLoading(false);}});
    return ()=>{active=false;};
  },[request]);
  useEffect(()=>{if(source && !loading)saveDraft(key,{draft,options,history:history.slice(-25),style,step,notice:generationNotice,requirements:requirementsReady?requirements:undefined});},[key,source,draft,options,history,style,step,generationNotice,requirements,requirementsReady,loading]);
  async function selectAsset(id) {
    const token=++sequence.current;setAssetId(id);setLoading(true);setRequirementsReady(false);setError('');setRetryEdit(null);setSource(null);setDraft(null);setStep(0);setSaved('');
    try {
      const result=await request(`/documents/assets/${encodeURIComponent(id)}/editor`,{timeoutMs:60000});
      if(token!==sequence.current)return;
      if(!result.editor?.profile)throw new Error('This resume is still processing. Try again shortly.');
      const cv=normalizeCv({...result.editor.profile,order:result.editor.section_order || result.editor.profile.order}),rev=result.editor.revision || 0;
      setRevision(rev);setSource(cv);setRequirements(requirementsForJob(job));
      const restored=readDraft(draftKey(userId,requirementsForJob(job),id,rev));
      if(restored?.requirements){setRequirements({...requirementsForJob(job),...restored.requirements});setRequirementsReady(true);}
      setDraft(restored?.draft || null);setHistory(restored?.history || []);setStyle(restored?.style || {font:'sans',accent:'#000000'});
      setGenerationNotice(typeof restored?.notice==='string'?restored.notice:'');setOptions(restored?.options || {...initialOptions(),confirmations:initialConfirmations});setStep(restored?.draft ? 2 : 0);
      const [analysis,stored]=await Promise.all([
        restored?.requirements ? Promise.resolve({requirements:restored.requirements}) : request('/cv-customization/analyze',{method:'POST',body:{asset_id:id,job_id:job.id,revision:rev},timeoutMs:120000}),
        request('/cv-customization/versions',{method:'POST',body:{asset_id:id,job_id:job.id,revision:rev}}).catch(()=>({versions:[]}))
      ]);
      if(token!==sequence.current)return;
      if(!analysis.requirements)throw new Error('Unable to analyze this job. Please retry.');
      setRequirements({...requirementsForJob(job),...analysis.requirements});setRequirementsReady(true);setVersions(stored.versions || []);
    } catch(e){if(token===sequence.current)setError(e.message);}finally{if(token===sequence.current)setLoading(false);}
  }
  function edit(next,{group}={}){setGenerationNotice('');if(!group || editGroup.current!==group)setHistory(h=>[...h.slice(-24),draft || source]);editGroup.current=group;setDraft(reconcileTextFormats(draft || source,next));setSaved('');}
  function selectField(anchor,fromPreview=false){editGroup.current=null;setSelection(anchor);if(fromPreview){setTab('editor');setPendingFocus(anchor);}}
  useEffect(()=>{if(!pendingFocus || tab!=='editor')return;const frame=requestAnimationFrame(()=>{const candidates=[...modal.current.querySelectorAll('[data-editor-anchor]')];const field=candidates.find(n=>n.dataset.editorAnchor===pendingFocus);field?.focus({preventScroll:true});field?.scrollIntoView({block:'nearest'});setPendingFocus('');});return()=>cancelAnimationFrame(frame);},[pendingFocus,tab]);
  async function generate(tweak='',sections=options.sections) {
    const token=++sequence.current;setBusy(true);setError('');setRetryEdit(null);
    try {
      const result=await request('/cv-customization/generate',{method:'POST',body:{asset_id:assetId,job_id:job.id,revision,options:{...options,sections,instruction:tweak},working_cv:draft},timeoutMs:120000});
      if(token!==sequence.current)return;
      if(!result.draft)throw new Error('No resume was returned. Please retry.');
      edit(result.draft);setGenerationNotice(result.notice || '');setStep(2);if(result.requirements)setRequirements(result.requirements);
      if(tweak){setMessages(m=>[...m,{request:tweak,response:result.notice || 'Your resume has been updated.'}]);setInstruction('');}
    }catch(e){if(token===sequence.current){setError(e.message);setRetryEdit({tweak,sections});}}finally{if(token===sequence.current)setBusy(false);}
  }
  async function saveVersion() {
    const snapshot=draft || source;
    const result=await request('/cv-customization/save',{method:'POST',body:{asset_id:assetId,job_id:job.id,revision,cv:snapshot,style},timeoutMs:60000});
    if(!result.asset_id)throw new Error('Unable to save this resume. Please retry.');
    setSaved(JSON.stringify([snapshot,style]));
  }
  async function download(format) {
    flushSync(()=>document.activeElement?.blur());setExporting(true);setError('');setRetryEdit(null);
    try {
      await saveVersion();
      const result=await request('/cv-customization/export',{method:'POST',body:{asset_id:assetId,revision,cv:draft || source,style,format},timeoutMs:90000});
      if(!result.data_base64)throw new Error('Download unavailable. Please retry.');
      const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(result.data_base64),c=>c.charCodeAt(0))],{type:result.mime_type}));
      const a=document.createElement('a');a.href=url;a.download=result.filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){setError(e.message);}finally{setExporting(false);}
  }
  const changed=source && draft ? Object.keys(SECTION_LABELS).filter(k=>JSON.stringify(source[k])!==JSON.stringify(draft[k])) : [];
  const selector=<span className="cv-resume-selector"><span aria-hidden="true">Select ?</span><select aria-label="Select resume" value={assetId} onChange={e=>selectAsset(e.target.value)}>{assets.map(a=><option key={a.asset_id} value={a.asset_id} disabled={!!a.status && a.status!=='ready'}>{a.filename || a.display_name || 'Resume'}</option>)}</select></span>;
  return createPortal(<div className="cv-overlay" onMouseDown={e=>{if(e.target===e.currentTarget)close();}}><section className={`cv-drawer ${step===2 ? 'cv-drawer--review' : ''}`} role="dialog" aria-modal="true" aria-labelledby="cv-customize-title" ref={modal}>
    <header className="cv-drawer-header"><button type="button" className="cv-close" aria-label="Close customization" onClick={close}><CvIcon name="close"/></button><h2 id="cv-customize-title">Generate Your Custom Resume</h2><div className="cv-mode-menu"><button type="button" className="cv-secondary" aria-expanded={menu} onClick={()=>setMenu(!menu)}>⚙ Custom Mode ▾</button>{menu && <div className="cv-mode-popover"><label>Resume{selector}</label>{versions.length>0 && <label>Saved versions<select aria-label="Saved tailored versions" defaultValue="" onChange={e=>{const v=versions.find(v=>v.asset_id===e.target.value);if(v){edit(v.cv);setStyle(v.style || style);setStep(2);setMenu(false);}}}><option value="">Select version</option>{versions.map(v=><option key={v.asset_id} value={v.asset_id}>{new Date(v.saved_at).toLocaleString()}</option>)}</select></label>}<a href={`/documents?job=${encodeURIComponent(job.id)}`}>Manage resumes</a></div>}</div></header>
    {step<2 && <nav className="cv-steps" aria-label="Customization steps">{['See Your Difference','Align Your Resume','Review Your New Resume'].map((title,i)=><button type="button" key={title} aria-current={step===i ? 'step':undefined} className={step>i ? 'is-complete':''} disabled={!source || !requirementsReady || busy || loading || (i===2 && !draft)} onClick={()=>setStep(i)}><span>{i+1}</span>{title}</button>)}</nav>}
    {error && <div className="cv-error" role="alert">{error}<button type="button" onClick={()=>retryEdit?generate(retryEdit.tweak,retryEdit.sections):selectAsset(assetId)}>Retry</button></div>}
    <div className="cv-drawer-body">{loading || busy ? <div className="cv-loading" role="status"><span className="cv-spinner"/><h3>{busy ? 'Generating Your New Resume...' : 'Analyzing Your Resume...'}</h3><p>{busy ? 'Updating your selected sections.' : 'This usually takes a few seconds.'}</p></div>
      : !source ? <div className="cv-empty"><h3>Upload Your Resume</h3><a className="cv-primary" href={`/documents?job=${encodeURIComponent(job.id)}`}>Upload Resume</a></div>
      : !requirementsReady ? <div className="cv-empty"><h3>Assessment unavailable</h3><p>Retry the job analysis to compare this resume. Your saved wording is preserved.</p></div>
      : step===0 ? <CvAssessment cv={source} job={requirements} assessment={baseline} selector={selector} resumeLabel={(assets.find(a=>a.asset_id===assetId)?.filename || assets.find(a=>a.asset_id===assetId)?.display_name || source.name).replace(/\.(pdf|docx?)$/i,'')}/>
      : step===1 ? <CvEnhancements assessment={baseline} options={options} onChange={setOptions}/>
      : <div className="cv-review-layout"><aside className="cv-review-sidebar"><nav className="cv-review-tabs" aria-label="Resume tools">{[['rewrite','AI Rewrite'],['editor','Editor'],['style','Style']].map(([id,label])=><button type="button" key={id} aria-pressed={tab===id} onClick={()=>setTab(id)}>{label}</button>)}</nav><div className="cv-review-panel">{tab==='rewrite' ? <><div className="cv-review-result"><div><p>{assessment.score > baseline.score ? 'Great! Your score jumped from' : 'Your resume match' } <strong>{baseline.score?.toFixed(1)} → {assessment.score?.toFixed(1)}</strong></p><Score assessment={assessment}/></div>{changed.length>0 && <><h3>See What’s Changed</h3><ul>{changed.map(k=><li key={k}>{SECTION_LABELS[k]} updated</li>)}</ul></>}{generationNotice && <p className="cv-generation-notice" role="status">{generationNotice}</p>}</div><div className="cv-chat-prompts">{['Use stronger action verbs for my latest experience','Shorten my summary to remove filler words','Remove skills not related to this job'].map(t=><button type="button" key={t} onClick={()=>generate(t,t.startsWith('Shorten')?['summary']:t.startsWith('Remove')?['skills']:['experience'])}>{t} ↑</button>)}</div>{messages.map((m,i)=><div className="cv-chat-message" key={i}><p>{m.request}</p><small>{m.response}</small></div>)}<details className="cv-diff-details"><summary>Review changes</summary><CvChangeReview source={source} cv={draft} onChange={edit}/></details></> : tab==='editor' ? <CvSideEditor cv={draft} onChange={edit} selection={selection} onSelect={selectField} baseResumeUrl={`/documents/assets/${encodeURIComponent(assetId)}/edit`}/> : <div className="cv-style-controls"><label>Typography<select value={style.font} onChange={e=>setStyle({...style,font:e.target.value})}><option value="sans">Modern sans</option><option value="serif">Classic serif</option></select></label><label>Accent color<input type="color" value={style.accent} onChange={e=>setStyle({...style,accent:e.target.value})}/></label></div>}</div>{tab==='rewrite' && <form className="cv-chat-input" onSubmit={e=>{e.preventDefault();if(instruction.trim())generate(instruction.trim());}}><textarea aria-label="Tell me how you’d like to tweak your resume" placeholder="Tell me how you’d like to tweak your resume..." value={instruction} maxLength={800} onChange={e=>setInstruction(e.target.value)}/><button type="submit" aria-label="Send message" disabled={!instruction.trim()}>↑</button></form>}<button type="button" className="cv-undo" disabled={!history.length} onClick={()=>{setDraft(history.at(-1));setHistory(history.slice(0,-1));setSaved('');}}>Undo edit</button></aside>
        <section className="cv-review-document"><header><strong>{draft.name}_{requirements.title}</strong><label className="cv-edit-switch">Edit on resume <input type="checkbox" role="switch" checked={inline} onChange={e=>setInline(e.target.checked)}/><span aria-hidden="true"/></label></header><div className="cv-paper-stage"><CvPreview cv={draft} source={source} style={style} selection={selection} onSelect={selectField} onChange={edit} editable={inline} highlightChanges={tab==='rewrite'}/></div></section></div>}
    </div>
    {source && requirementsReady && !loading && <footer className="cv-drawer-footer">{step>0 && <button type="button" className="cv-back" aria-label="Back" disabled={busy} onClick={()=>setStep(step-1)}><CvIcon name="back"/></button>}{step===0 ? <button type="button" className="cv-primary" disabled={busy || !!error} onClick={()=>setStep(1)}>Improve My Resume for This Job</button> : step===1 ? <button type="button" className="cv-primary" disabled={busy || !options.sections.length} onClick={()=>generate()}>Generate My New Resume</button> : <><div className="cv-download-menu"><button type="button" className="cv-secondary" disabled={exporting || busy} onClick={()=>download('pdf')}>{exporting ? 'Preparing download...' : '↓ Download Resume'}</button><button type="button" className="cv-format" disabled={exporting || busy} onClick={()=>download('docx')}>DOCX</button></div><button type="button" className="cv-primary" disabled={exporting || busy} onClick={async()=>{try{await saveVersion();close();}catch(e){setError(e.message);}}}>{saved===JSON.stringify([draft,style]) ? 'Done' : 'Save Resume'}</button></>}</footer>}
  </section></div>,document.body);
}
